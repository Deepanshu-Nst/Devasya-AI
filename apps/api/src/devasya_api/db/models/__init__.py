"""ORM models mapping migrations 0002-0007. For queries only: never ``create_all``.

Writes use Core ``insert()``/``update()`` with explicit column lists because ``devasya_app``
holds column-level privileges (and cannot read ``outbox_events`` or ``yjs_state`` at all).
"""

from devasya_api.db.models.agent import (
    AgentRun,
    AgentRunEvent,
    Changeset,
    ChangesetEvent,
    ToolInvocation,
)
from devasya_api.db.models.block import Block
from devasya_api.db.models.conversation import Conversation, Message, MessageCitation
from devasya_api.db.models.graph import (
    AgentSubtask,
    KgEdge,
    KgEvidence,
    KgMergeCandidate,
    KgNode,
    KgPageState,
    SecurityEvent,
)
from devasya_api.db.models.invitation import WorkspaceInvitation
from devasya_api.db.models.knowledge import EMBEDDING_DIMENSIONS, BlockEmbedding, PageIndexStatus
from devasya_api.db.models.mcp import McpAccessToken, McpConnection, McpConnectionSecret, McpTool
from devasya_api.db.models.membership import Membership
from devasya_api.db.models.outbox import OutboxEvent
from devasya_api.db.models.page import Page
from devasya_api.db.models.page_document import PageDocument
from devasya_api.db.models.user import User
from devasya_api.db.models.voice import VoiceSession
from devasya_api.db.models.workspace import Workspace

__all__ = [
    "EMBEDDING_DIMENSIONS",
    "AgentRun",
    "AgentRunEvent",
    "AgentSubtask",
    "Block",
    "BlockEmbedding",
    "Changeset",
    "ChangesetEvent",
    "Conversation",
    "KgEdge",
    "KgEvidence",
    "KgMergeCandidate",
    "KgNode",
    "KgPageState",
    "McpAccessToken",
    "McpConnection",
    "McpConnectionSecret",
    "McpTool",
    "Membership",
    "Message",
    "MessageCitation",
    "OutboxEvent",
    "Page",
    "PageDocument",
    "PageIndexStatus",
    "SecurityEvent",
    "ToolInvocation",
    "User",
    "VoiceSession",
    "Workspace",
    "WorkspaceInvitation",
]
