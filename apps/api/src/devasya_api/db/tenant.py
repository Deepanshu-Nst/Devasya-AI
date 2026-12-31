"""Request-scoped tenant transaction.

Every tenant query goes through :func:`get_tenant_session`: it opens one transaction on a
pooled connection, sets ``app.user_id`` from the verified principal (transaction-local),
commits when the handler returns, and rolls back on any error.

The dependency uses ``scope="function"`` so the commit happens before the response is sent;
a client can never observe a success response whose transaction later fails to commit.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.db.rls import set_request_context


async def get_tenant_session(
    request: Request, principal: PrincipalDep
) -> AsyncIterator[AsyncSession]:
    factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with factory() as session, session.begin():
        await set_request_context(session, principal.user_id)
        yield session


TenantSession = Annotated[AsyncSession, Depends(get_tenant_session, scope="function")]
