"""The coaching rules as a file, for Claude Projects or ChatGPT instructions."""

from fastapi import APIRouter, Response

from app.deps import SettingsDep
from app.mcp.rules import coaching_rules

router = APIRouter(prefix="/api", tags=["rules"])


@router.get("/rules")
async def download_rules(settings: SettingsDep) -> Response:
    """Public: the same text the connector and the context pack carry."""
    return Response(
        coaching_rules(settings.dira_enabled) + "\n",
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="kazi-hakika-rules.md"'},
    )
