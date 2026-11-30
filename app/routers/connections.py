"""Connected apps: see which AI apps you allowed in, and disconnect them.

Always there, even while the connector is off, so access can always be ended."""

import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel

from app.deps import AuthDep, UserDb
from app.services import oauth

router = APIRouter(prefix="/api/connections", tags=["connections"])


class ConnectionOut(BaseModel):
    id: uuid.UUID
    client_name: str
    redirect_hosts: list[str]
    scopes: list[str]
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime


@router.get("")
def list_connections(auth: AuthDep, db: UserDb) -> list[ConnectionOut]:
    return [ConnectionOut(**vars(c)) for c in oauth.connections(db, auth.user_id)]


@router.delete("/{grant_id}", status_code=status.HTTP_204_NO_CONTENT)
def disconnect(grant_id: uuid.UUID, auth: AuthDep, db: UserDb) -> Response:
    """Deletes the grant; its access and refresh tokens go with it at once."""
    if not oauth.disconnect(db, auth.user_id, grant_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="That app isn't connected.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
