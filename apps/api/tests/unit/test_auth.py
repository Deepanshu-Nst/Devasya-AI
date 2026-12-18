from __future__ import annotations

from fastapi import Depends, FastAPI
from httpx import AsyncClient

from devasya_api.auth.dependencies import require_principal
from devasya_api.auth.protocols import Principal


async def test_require_principal_fails_closed(app: FastAPI, client: AsyncClient) -> None:
    @app.get("/_t/protected")
    async def protected(p: Principal = Depends(require_principal)) -> dict[str, str]:  # noqa: B008
        return {"user": str(p.user_id)}

    r = await client.get("/_t/protected", headers={"Authorization": "Bearer anything"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "auth_not_configured"
