"""Hybrid retrieval: PostgreSQL full-text + pgvector, fused with RRF, reranked (M3).

Entry point: :func:`devasya_api.retrieval.service.retrieve`.
"""

from devasya_api.retrieval.rrf import FusedItem, reciprocal_rank_fusion
from devasya_api.retrieval.service import retrieve
from devasya_api.retrieval.types import RetrievalResult, RetrievedBlock

__all__ = [
    "FusedItem",
    "RetrievalResult",
    "RetrievedBlock",
    "reciprocal_rank_fusion",
    "retrieve",
]
