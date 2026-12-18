"""Retrieval boundary.

M1 boundary, implementation in M3.

Plan: hybrid retrieval combining PostgreSQL full-text search and pgvector similarity, fused
with Reciprocal Rank Fusion (RRF), then re-ranked by a cross-encoder. Every result carries
citation fields so answers can link back to the source.
"""
