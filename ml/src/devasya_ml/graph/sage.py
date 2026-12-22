"""GraphSAGE link predictor in plain PyTorch (no PyG).

Encoder: a learnable node embedding concatenated to the input features, then two SAGE
layers with the mean aggregator,
``h' = W_self h + W_neigh mean_{u in N(v)} h_u`` (ReLU + dropout between layers), over the
training graph only. Input features: node-type one-hot plus normalised log degree (training
degree). Decoder: MLP on the Hadamard product ``h_u * h_v`` -> logit. Loss: binary
cross-entropy against uniformly sampled non-edges. To avoid learning "the edge is in my own
neighbourhood", every epoch a random share (``supervision_ratio``) of the training edges is
removed from message passing and used as the positive targets. Early stopping on validation
ROC-AUC.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from devasya_ml.graph.data import Edge, Graph, Split, sample_negatives
from devasya_ml.graph.metrics import roc_auc

if TYPE_CHECKING:  # pragma: no cover
    import torch


@dataclass(frozen=True, slots=True)
class SageConfig:
    hidden: int = 64
    dropout: float = 0.2
    learning_rate: float = 0.01
    weight_decay: float = 5e-4
    max_epochs: int = 300
    patience: int = 30
    min_epochs: int = 50  # no early stop (and no best-epoch pick) before this epoch
    supervision_ratio: float = 0.3
    # Learnable per-node embedding concatenated to the input features (transductive; 0 = off).
    # Type one-hot + degree alone cannot tell same-type nodes apart, so mean aggregation
    # collapses them; the embedding gives nodes an identity.
    embedding_dim: int = 32


def node_features(graph: Graph, train_edges: list[Edge], vocab: list[str]) -> torch.Tensor:
    import torch

    degree = [0] * graph.num_nodes
    for u, v in train_edges:
        degree[u] += 1
        degree[v] += 1
    top = math.log1p(max(degree) or 1)
    index = {t: i for i, t in enumerate(vocab)}
    x = torch.zeros(graph.num_nodes, len(vocab) + 1)
    for node, node_type in enumerate(graph.node_types):
        if node_type in index:
            x[node, index[node_type]] = 1.0
        x[node, -1] = math.log1p(degree[node]) / top
    return x


def mean_adjacency(num_nodes: int, edges: list[Edge]) -> torch.Tensor:
    """Row-normalised sparse adjacency (both directions); isolated rows stay zero."""
    import torch

    rows, cols = [], []
    for u, v in edges:
        rows += [u, v]
        cols += [v, u]
    degree = [0] * num_nodes
    for r in rows:
        degree[r] += 1
    values = [1.0 / degree[r] for r in rows]
    return torch.sparse_coo_tensor(
        torch.tensor([rows, cols], dtype=torch.long).reshape(2, -1),
        torch.tensor(values, dtype=torch.float32),
        (num_nodes, num_nodes),
        check_invariants=True,
    ).coalesce()


def build_model(in_dim: int, cfg: SageConfig, num_nodes: int = 0) -> Any:
    import torch
    from torch import nn

    class SageLayer(nn.Module):
        def __init__(self, d_in: int, d_out: int) -> None:
            super().__init__()
            self.self_lin = nn.Linear(d_in, d_out)
            self.neigh_lin = nn.Linear(d_in, d_out, bias=False)

        def forward(self, x: torch.Tensor, adj: torch.Tensor) -> torch.Tensor:
            out: torch.Tensor = self.self_lin(x) + self.neigh_lin(torch.sparse.mm(adj, x))
            return out

    class GraphSAGELinkPredictor(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.embedding = (
                nn.Embedding(num_nodes, cfg.embedding_dim) if cfg.embedding_dim else None
            )
            if self.embedding is not None:
                nn.init.normal_(self.embedding.weight, std=1.0)
            self.conv1 = SageLayer(in_dim + cfg.embedding_dim, cfg.hidden)
            self.conv2 = SageLayer(cfg.hidden, cfg.hidden)
            self.dropout = nn.Dropout(cfg.dropout)
            self.decoder = nn.Sequential(
                nn.Linear(cfg.hidden, cfg.hidden), nn.ReLU(), nn.Linear(cfg.hidden, 1)
            )

        def encode(self, x: torch.Tensor, adj: torch.Tensor) -> torch.Tensor:
            if self.embedding is not None:
                x = torch.cat([x, self.embedding.weight], dim=1)
            h = self.dropout(torch.relu(self.conv1(x, adj)))
            out: torch.Tensor = self.conv2(h, adj)
            return out

        def decode(self, h: torch.Tensor, pairs: torch.Tensor) -> torch.Tensor:
            out: torch.Tensor = self.decoder(h[pairs[:, 0]] * h[pairs[:, 1]]).view(-1)
            return out

    return GraphSAGELinkPredictor()


@dataclass
class SageResult:
    model: Any
    features: Any
    adjacency: Any
    best_epoch: int
    best_val_auc: float
    epochs_run: int
    final_loss: float

    def scores(self, pairs: list[Edge]) -> list[float]:
        import torch

        if not pairs:
            return []
        self.model.eval()
        with torch.inference_mode():
            h = self.model.encode(self.features, self.adjacency)
            logits = self.model.decode(h, torch.tensor(pairs, dtype=torch.long))
        return [float(x) for x in logits.tolist()]


def train_sage(
    graph: Graph, split: Split, vocab: list[str], cfg: SageConfig, seed: int
) -> SageResult:
    import torch

    torch.manual_seed(seed)
    rng = random.Random(seed)  # noqa: S311
    features = node_features(graph, split.train, vocab)
    full_adj = mean_adjacency(graph.num_nodes, split.train)
    model = build_model(features.shape[1], cfg, graph.num_nodes if cfg.embedding_dim else 0)
    optimizer = torch.optim.Adam(
        model.parameters(), lr=cfg.learning_rate, weight_decay=cfg.weight_decay
    )
    loss_fn = torch.nn.BCEWithLogitsLoss()
    train_set = set(split.train)
    best_auc, best_epoch, best_state, stale = -1.0, 0, None, 0
    loss_value = float("nan")
    epoch = 0
    for epoch in range(1, cfg.max_epochs + 1):
        model.train()
        edges = list(split.train)
        rng.shuffle(edges)
        k = max(1, int(len(edges) * cfg.supervision_ratio))
        targets, passing = edges[:k], edges[k:]
        adj = mean_adjacency(graph.num_nodes, passing)
        negatives = sample_negatives(graph.num_nodes, train_set, len(targets), rng)
        pairs = torch.tensor(targets + negatives, dtype=torch.long)
        labels = torch.cat([torch.ones(len(targets)), torch.zeros(len(negatives))])
        h = model.encode(features, adj)
        loss = loss_fn(model.decode(h, pairs), labels)
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
        loss_value = float(loss.item())

        result = SageResult(model, features, full_adj, epoch, 0.0, epoch, loss_value)
        val_auc = (
            roc_auc(result.scores(split.val), result.scores(split.val_neg)) if split.val else 0.0
        )
        if epoch < cfg.min_epochs:
            continue
        if val_auc > best_auc:
            best_auc, best_epoch, stale = val_auc, epoch, 0
            best_state = {k2: v.detach().clone() for k2, v in model.state_dict().items()}
        else:
            stale += 1
            if stale >= cfg.patience:
                break
    if best_state is not None:
        model.load_state_dict(best_state)
    return SageResult(model, features, full_adj, best_epoch, best_auc, epoch, loss_value)
