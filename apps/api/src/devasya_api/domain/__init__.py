"""Workspace domain services.

M1 boundary, implementation in M2.

Planned home of workspace, page/document and membership services. These will be plain
service classes that take an ``AsyncSession`` (with RLS context set) and enforce business
rules. Nothing is implemented in M1.
"""
