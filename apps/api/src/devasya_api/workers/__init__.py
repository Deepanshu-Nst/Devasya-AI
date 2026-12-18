"""Background work boundary.

M1 boundary, implementation in M2.

Planned: ARQ on Redis. There is deliberately no in-memory queue fallback: if Redis is
unavailable, enqueueing must fail rather than silently drop or run work inline.
"""
