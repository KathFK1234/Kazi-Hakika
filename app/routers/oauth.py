"""OAuth endpoints for AI apps (only exist while CONNECTOR_ENABLED is on).

/oauth/authorize itself is a page of the web app; it calls the two
/api/oauth endpoints below, which need the session (and, to decide, CSRF)."""

import json
from typing import Any
from urllib.parse import parse_qsl

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.db import get_sessionmaker
from app.deps import AuthDep, SettingsDep, SystemDb, client_ip, enforce
from app.services import oauth
from app.services.oauth import OAuthError, RedirectableError
from app.services.ratelimit import Limit

router = APIRouter(tags=["oauth"])

# What anyone else may store: these and the table cap. Claude and ChatGPT
# aren't counted here (see KNOWN_APPS).
REGISTER_PER_IP = Limit("oauth-register-ip", 30, 3600)
REGISTER_ALL = Limit("oauth-register-all", 300, 3600)
TOKEN_PER_IP = Limit("oauth-token-ip", 300, 60)
CONSENT_PER_USER = Limit("oauth-consent", 60, 3600)
MAX_PARAM = 4096

NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def _error(exc: OAuthError, status_code: int = 400) -> JSONResponse:
    return JSONResponse(
        {"error": exc.error, "error_description": exc.description},
        status_code=status_code,
        headers=NO_STORE,
    )


# --- discovery -------------------------------------------------------------


@router.get("/.well-known/oauth-protected-resource/mcp")
@router.get("/.well-known/oauth-protected-resource")
async def protected_resource(settings: SettingsDep) -> dict[str, Any]:
    return {
        "resource": settings.mcp_resource,
        "resource_name": settings.app_name,
        "authorization_servers": [settings.issuer],
        "scopes_supported": list(oauth.offered_scopes(settings.dira_enabled)),
        "bearer_methods_supported": ["header"],
        "resource_documentation": f"{settings.issuer}/connect",
        "resource_policy_uri": f"{settings.issuer}/privacy",
    }


@router.get("/.well-known/oauth-authorization-server")
async def authorization_server(settings: SettingsDep) -> dict[str, Any]:
    base = settings.issuer
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "registration_endpoint": f"{base}/oauth/register",
        "revocation_endpoint": f"{base}/oauth/revoke",
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "revocation_endpoint_auth_methods_supported": ["none"],
        # offline_access: ChatGPT asks for refresh tokens only if it's listed.
        "scopes_supported": [
            *oauth.offered_scopes(settings.dira_enabled),
            oauth.OFFLINE_ACCESS,
        ],
        "authorization_response_iss_parameter_supported": True,
        "client_id_metadata_document_supported": False,
        "service_documentation": f"{base}/connect",
        "op_policy_uri": f"{base}/privacy",
    }


# --- registration (RFC 7591) -----------------------------------------------


class RegisterIn(BaseModel):
    """Only what we use. Logos, contacts, keys and other URLs an app sends are
    ignored: never stored, shown or fetched."""

    model_config = ConfigDict(extra="ignore")

    client_name: Any = None
    redirect_uris: Any = None
    grant_types: Any = None
    response_types: Any = None


@router.post("/oauth/register", status_code=status.HTTP_201_CREATED)
async def register(request: Request) -> JSONResponse:
    enforce(request, TOKEN_PER_IP, client_ip(request))
    # Read here, not by FastAPI, so a bad body gets RFC 7591's own error.
    try:
        kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
        data = json.loads(await request.body()) if kind == "application/json" else None
    except ValueError, RecursionError:
        data = None
    if not isinstance(data, dict):
        return _error(OAuthError("invalid_client_metadata", "Send one JSON object."))
    body = RegisterIn.model_validate(data)
    # Known apps share one registration each, so they store nothing new and a
    # flood of others can't use up their turn.
    if oauth.known_app(body.redirect_uris) is None:
        enforce(request, REGISTER_PER_IP, client_ip(request))
        enforce(request, REGISTER_ALL, "all")
    grants = body.grant_types or ["authorization_code"]
    responses = body.response_types or ["code"]
    try:
        # Apps that ask for a client secret are told they are public clients
        # instead (RFC 7591 lets the server decide).
        if not isinstance(grants, list) or "authorization_code" not in grants:
            raise OAuthError("invalid_client_metadata", "grant_types needs authorization_code.")
        if not isinstance(responses, list) or "code" not in responses:
            raise OAuthError("invalid_client_metadata", "response_types needs code.")
        client = await run_in_threadpool(
            oauth.register, get_sessionmaker(request), body.client_name, body.redirect_uris
        )
    except OAuthError as exc:
        return _error(exc, 503 if exc.error == "temporarily_unavailable" else 400)
    return JSONResponse(
        {
            "client_id": client.client_id,
            "client_id_issued_at": int(client.created_at.timestamp()),
            "client_name": client.client_name,
            "redirect_uris": client.redirect_uris,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        },
        status_code=status.HTTP_201_CREATED,
        headers=NO_STORE,
    )


# --- token and revocation --------------------------------------------------


async def _form(request: Request) -> dict[str, str]:
    """A form body, each field at most once (OAuth 2.1 section 3.2.2)."""
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if kind != "application/x-www-form-urlencoded":
        raise OAuthError("invalid_request", "Send application/x-www-form-urlencoded.")
    if "authorization" in request.headers:
        raise OAuthError("invalid_request", "Public clients send client_id in the body only.")
    body = await request.body()
    try:
        pairs = parse_qsl(
            body.decode("ascii"), keep_blank_values=True, max_num_fields=30, errors="strict"
        )
    except ValueError:
        raise OAuthError("invalid_request", "The form couldn't be read.") from None
    form: dict[str, str] = {}
    for key, value in pairs:
        if key in form:
            raise OAuthError("invalid_request", "A field was sent twice.")
        if len(value) > MAX_PARAM or "\x00" in value:
            raise OAuthError("invalid_request", "A field is not valid.")
        form[key] = value
    return form


@router.post("/oauth/token")
async def token(request: Request, settings: SettingsDep) -> Response:
    enforce(request, TOKEN_PER_IP, client_ip(request))
    sessions = get_sessionmaker(request)
    try:
        form = await _form(request)
        kind = form.get("grant_type")
        if kind == "authorization_code":
            exchange = oauth.exchange_code
        elif kind == "refresh_token":
            exchange = oauth.refresh
        else:
            raise OAuthError("unsupported_grant_type", "Use authorization_code or refresh_token.")
        pair = await run_in_threadpool(exchange, sessions, settings.mcp_resource, form)
    except OAuthError as exc:
        return _error(exc, 401 if exc.error == "invalid_client" else 400)
    return JSONResponse(
        {
            "access_token": pair.access_token,
            "token_type": "Bearer",
            "expires_in": pair.expires_in,
            "refresh_token": pair.refresh_token,
            "scope": " ".join(pair.scopes),
        },
        headers=NO_STORE,
    )


@router.post("/oauth/revoke")
async def revoke(request: Request) -> Response:
    enforce(request, TOKEN_PER_IP, client_ip(request))
    sessions = get_sessionmaker(request)
    try:
        form = await _form(request)
        await run_in_threadpool(oauth.revoke_token, sessions, form)
    except OAuthError as exc:
        return _error(exc, 401 if exc.error == "invalid_client" else 400)
    return Response(status_code=200, headers=NO_STORE)


# --- consent (the web app's /oauth/authorize page) -------------------------


class ConsentParams(BaseModel):
    """The query string the app sent the browser here with."""

    model_config = ConfigDict(extra="forbid")

    client_id: str = Field(default="", max_length=64)
    redirect_uri: str = Field(default="", max_length=oauth.MAX_REDIRECT_URI)
    response_type: str = Field(default="", max_length=64)
    code_challenge: str = Field(default="", max_length=128)
    code_challenge_method: str = Field(default="", max_length=16)
    scope: str = Field(default="", max_length=1000)
    resource: str = Field(default="", max_length=512)
    state: str | None = Field(default=None, max_length=oauth.MAX_STATE)


class DecisionIn(ConsentParams):
    approve: bool
    scopes: list[str] = Field(default_factory=list, max_length=10)


class ConsentOut(BaseModel):
    client_name: str
    redirect_host: str
    loopback: bool
    scopes: list[str]


class ReturnTo(BaseModel):
    return_to: str


def _parse(
    request: Request, db: SystemDb, settings: SettingsDep, body: ConsentParams
) -> oauth.AuthorizeRequest:
    params = {
        k: v
        for k, v in body.model_dump().items()
        if k in ConsentParams.model_fields and v is not None
    }
    try:
        return oauth.parse_authorize(
            db, settings.issuer, settings.mcp_resource, params, dira=settings.dira_enabled
        )
    except RedirectableError as exc:
        # The app may hear about this one, but only if the person follows the
        # link: we never bounce a browser on to a self-registered address.
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail={"message": exc.description, "return_to": exc.return_to},
        ) from None
    except OAuthError as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail={"message": exc.description, "return_to": None}
        ) from None
    finally:
        db.rollback()


@router.post("/api/oauth/request")
def consent_request(
    body: ConsentParams, request: Request, auth: AuthDep, db: SystemDb, settings: SettingsDep
) -> ConsentOut:
    """What the consent page shows: who is asking, for what, and where the answer goes."""
    enforce(request, CONSENT_PER_USER, str(auth.user_id))
    req = _parse(request, db, settings, body)
    return ConsentOut(
        client_name=req.client_name,
        redirect_host=oauth.redirect_host(req.redirect_uri),
        loopback=oauth.is_loopback(req.redirect_uri),
        scopes=req.scopes,
    )


@router.post("/api/oauth/decision")
def consent_decision(
    body: DecisionIn, request: Request, auth: AuthDep, db: SystemDb, settings: SettingsDep
) -> ReturnTo:
    enforce(request, CONSENT_PER_USER, str(auth.user_id))
    req = _parse(request, db, settings, body)
    if not body.approve:
        url = oauth.return_url(settings.issuer, req.redirect_uri, req.state, error="access_denied")
        return ReturnTo(return_to=url)
    # Never more than the app asked for, and never more than was ticked.
    granted = [s for s in req.scopes if s in body.scopes]
    if not granted:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Tick at least one permission."
        )
    try:
        code = oauth.issue_code(get_sessionmaker(request), auth.user_id, req, granted)
    except OAuthError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=exc.description) from None
    return ReturnTo(
        return_to=oauth.return_url(settings.issuer, req.redirect_uri, req.state, code=code)
    )
