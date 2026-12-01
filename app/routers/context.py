"""The context pack: Markdown to copy into any chatbot. It sends nothing anywhere."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from app.deps import AuthDep, SettingsDep, UserDb, enforce
from app.mcp.rules import coaching_rules
from app.routers.applications import detail
from app.services import context_pack
from app.services.digest import today_eat
from app.services.ratelimit import Limit

router = APIRouter(prefix="/api", tags=["context"])

PACKS_PER_USER = Limit("context-pack", 60, 3600)


@router.get("/context-pack")
def get_context_pack(
    request: Request,
    auth: AuthDep,
    db: UserDb,
    settings: SettingsDep,
    application_id: Annotated[uuid.UUID | None, Query()] = None,
) -> Response:
    enforce(request, PACKS_PER_USER, str(auth.user_id))
    role = detail(db, auth.user_id, application_id) if application_id else None
    text = context_pack.build(
        db, auth.user_id, coaching_rules(settings.dira_enabled), settings.issuer, today_eat(), role
    )
    return Response(text, media_type="text/markdown; charset=utf-8")
