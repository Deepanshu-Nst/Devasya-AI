"""Errors raised by the embedding and reranking providers. Messages never carry text."""

from __future__ import annotations


class KnowledgeError(Exception):
    """Base class for provider failures."""


class EmbeddingDimensionError(KnowledgeError):
    """A vector did not have the dimension the database column and model spec require."""


class ProviderUnavailableError(KnowledgeError):
    """The provider is disabled or its model could not be loaded."""
