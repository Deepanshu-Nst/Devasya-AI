import json
import math
from pathlib import Path

import pytest

from devasya_ml.graph.data import (
    GraphExport,
    graph_from_export,
    load_export,
    ranking_candidates,
    split_edges,
)
from devasya_ml.graph.heuristics import adjacency, heuristic_scorers
from devasya_ml.graph.metrics import average_precision, hits_and_mrr, rank_of_positive, roc_auc

FIXTURE = Path(__file__).parent / "fixtures" / "kg-small.json"


def test_loader_drops_unusable_edges() -> None:
    graph = load_export(FIXTURE)
    assert graph.num_nodes == 48
    assert graph.dropped["status"] == 2 and graph.dropped["self_loop"] == 1
    assert all(u < v for u, v in graph.edges)
    assert len(graph.edges) == len(set(graph.edges))
    assert len(graph.sha256) == 64


def test_loader_rejects_duplicate_nodes_and_counts_dangling() -> None:
    export = GraphExport.model_validate(
        {
            "nodes": [{"id": "a", "type": "person"}, {"id": "b", "type": "page"}],
            "edges": [
                {"source": "a", "target": "b", "type": "MENTIONS"},
                {"source": "b", "target": "a", "type": "MENTIONS"},
                {"source": "a", "target": "zz", "type": "MENTIONS"},
            ],
        }
    )
    graph = graph_from_export(export)
    assert graph.edges == [(0, 1)]
    assert graph.dropped["duplicate"] == 1 and graph.dropped["dangling"] == 1
    with pytest.raises(ValueError, match="duplicate node"):
        graph_from_export(
            GraphExport.model_validate(
                {"nodes": [{"id": "a", "type": "x"}, {"id": "a", "type": "x"}], "edges": []}
            )
        )


def test_split_is_deterministic_disjoint_and_leak_free() -> None:
    graph = load_export(FIXTURE)
    split = split_edges(graph, val_frac=0.1, test_frac=0.2, seed=3)
    again = split_edges(graph, val_frac=0.1, test_frac=0.2, seed=3)
    assert split.train == again.train and split.test == again.test
    assert split.test_neg == again.test_neg
    train, val, test = set(split.train), set(split.val), set(split.test)
    assert not train & val and not train & test and not val & test
    assert train | val | test == set(graph.edges)
    assert len(split.val_neg) == len(val) and len(split.test_neg) == len(test)
    assert not (set(split.val_neg) | set(split.test_neg)) & set(graph.edges)
    assert not set(split.val_neg) & set(split.test_neg)
    # every node with an edge keeps at least one training edge (spanning forest)
    degree_train = [len(a) for a in adjacency(graph.num_nodes, split.train)]
    degree_full = [len(a) for a in adjacency(graph.num_nodes, graph.edges)]
    assert all(t > 0 for t, f in zip(degree_train, degree_full, strict=True) if f > 0)


def test_ranking_candidates_exclude_true_neighbours() -> None:
    graph = load_export(FIXTURE)
    split = split_edges(graph, val_frac=0.1, test_frac=0.2, seed=3)
    for (u, v), negatives in ranking_candidates(split, graph.num_nodes, split.test, 20, 1):
        assert len(negatives) <= 20
        for a, w in negatives:
            assert a == u and w not in (u, v)
            assert (min(u, w), max(u, w)) not in split.full


def test_metrics() -> None:
    assert roc_auc([3, 4], [1, 2]) == 1.0
    assert roc_auc([1], [2]) == 0.0
    assert roc_auc([1, 1], [1, 1]) == 0.5
    assert average_precision([3, 4], [1, 2]) == 1.0
    assert average_precision([1], [1]) == 0.5  # ties are pessimistic
    assert rank_of_positive(5, [1, 2, 9]) == 2
    assert rank_of_positive(1, [1, 1]) == 2
    out = hits_and_mrr([1, 2, 30], ks=(1, 10))
    assert out["hits@1"] == pytest.approx(1 / 3)
    assert out["hits@10"] == pytest.approx(2 / 3)
    assert out["mrr"] == pytest.approx((1 + 0.5 + 1 / 30) / 3)


def test_heuristics() -> None:
    #   0 - 1 - 2,  0 - 2,  2 - 3
    adj = adjacency(4, [(0, 1), (1, 2), (0, 2), (2, 3)])
    s = heuristic_scorers(adj)
    assert s["common_neighbours"](0, 3) == 1.0
    assert s["jaccard"](0, 3) == pytest.approx(1 / 2)  # {1,2} vs {2}
    assert s["adamic_adar"](0, 3) == pytest.approx(1 / math.log(3))
    assert s["preferential_attachment"](0, 3) == 2.0


def test_graphsage_trains_and_is_seeded(tmp_path: Path) -> None:
    """On a 48-node graph GraphSAGE does not generalise better than the heuristics (that is
    reported, not hidden); here we check that it learns the training edges and is seeded."""
    pytest.importorskip("torch")
    import random

    from devasya_ml.graph.data import sample_negatives
    from devasya_ml.graph.sage import SageConfig, train_sage

    graph = load_export(FIXTURE)
    split = split_edges(graph, val_frac=0.1, test_frac=0.2, seed=3)
    cfg = SageConfig(hidden=16, embedding_dim=8, max_epochs=150, min_epochs=20, patience=40)
    result = train_sage(graph, split, graph.type_vocab(), cfg, seed=0)
    again = train_sage(graph, split, graph.type_vocab(), cfg, seed=0)
    assert result.scores(split.test) == again.scores(split.test)  # seeded
    assert 1 <= result.best_epoch <= result.epochs_run <= 150
    negatives = sample_negatives(graph.num_nodes, split.full, len(split.train), random.Random(5))
    train_auc = roc_auc(result.scores(split.train), result.scores(negatives))
    assert train_auc > 0.75


def test_evaluate_cli_writes_report_and_artifact(tmp_path: Path) -> None:
    pytest.importorskip("torch")
    from devasya_ml.graph.evaluate import run
    from devasya_ml.registry import inspect_artifact
    from devasya_ml.training.config import LinkPredictionConfig

    cfg = LinkPredictionConfig(
        version="0.0.1",
        name="test-sage",
        seed=1,
        val_fraction=0.1,
        test_fraction=0.2,
        ranking_negatives=20,
        hidden=8,
        dropout=0.0,
        learning_rate=0.01,
        weight_decay=0.0,
        max_epochs=30,
        min_epochs=5,
        patience=10,
        embedding_dim=4,
        supervision_ratio=0.3,
        extra_seeds=(2,),
        min_edges=10,
    )
    out = run(FIXTURE, cfg, reports_dir=tmp_path / "reports", artifacts_root=tmp_path / "art")
    report = json.loads((out / "report.json").read_text())
    assert report["kind"] == "link_prediction"
    methods = report["details"]["methods"]
    assert set(methods) == {
        "common_neighbours",
        "jaccard",
        "adamic_adar",
        "preferential_attachment",
        "graphsage",
    }
    for row in methods.values():
        assert {"test_auc", "test_ap", "test_hits@10", "test_hits@20", "test_mrr"} <= set(row)
    record = inspect_artifact(tmp_path / "art" / "link_prediction" / "0.0.1")
    assert record.valid and record.task == "link_prediction"
    # a second run never overwrites the immutable artifact
    out2 = run(FIXTURE, cfg, reports_dir=tmp_path / "reports2", artifacts_root=tmp_path / "art")
    assert (
        "skipped" in json.loads((out2 / "report.json").read_text())["config"]["notes"]["artifact"]
    )
