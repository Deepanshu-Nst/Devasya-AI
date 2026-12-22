"""Aggregates all v1 routes under ``/api/v1``."""

from __future__ import annotations

from fastapi import APIRouter

from devasya_api.api.v1 import (
    agent_runs,
    ask,
    changesets,
    conversations,
    evaluation,
    graph,
    health,
    invitations,
    mcp_connections,
    mcp_tokens,
    me,
    members,
    pages,
    responsible_ai,
    search,
    voice,
    workspace_home,
    workspaces,
)

router = APIRouter(prefix="/api/v1")
router.include_router(health.router)
router.include_router(me.router)
router.include_router(workspaces.router)
router.include_router(workspace_home.router)
router.include_router(pages.router)
router.include_router(members.router)
router.include_router(invitations.router)
router.include_router(search.router)
router.include_router(conversations.router)
router.include_router(ask.router)
router.include_router(agent_runs.router)
router.include_router(changesets.router)
router.include_router(evaluation.router)
router.include_router(mcp_tokens.router)
router.include_router(mcp_connections.router)
router.include_router(voice.router)
router.include_router(graph.router)
router.include_router(responsible_ai.router)
