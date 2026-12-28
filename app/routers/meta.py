from typing import Any

from fastapi import APIRouter, Request

router = APIRouter(prefix="/api", tags=["meta"])


@router.get("/meta")
async def meta(request: Request) -> dict[str, Any]:
    settings = request.app.state.settings
    return {
        "name": settings.app_name,
        "tagline": settings.app_tagline,
        "features": {
            "dira": settings.dira_enabled,
            "connector": settings.connector_enabled,
            "assistant": settings.assistant_enabled,
            "assistant_tracker": settings.tracker_chat,
            "invite_only": settings.invite_only,
            "terms": settings.terms_published,
            "counts": settings.daily_counts_enabled,
            # So /privacy names the service that really sends the emails.
            "email": settings.email_provider,
        },
        "links": {
            "feedback": settings.feedback_url,
            "tip_kenya": settings.tip_url_kenya,
            "tip_international": settings.tip_url_international,
        },
    }
