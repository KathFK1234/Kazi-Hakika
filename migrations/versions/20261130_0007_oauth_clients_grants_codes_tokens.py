"""OAuth: clients, grants, codes and tokens for the connector (Phase 3)

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-30 12:00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "kazi_app"
CURRENT_USER_ID = "NULLIF(current_setting('app.user_id', true), '')::uuid"
# The SHA-256 of the code or token a request presented: lets that one row be
# read before its owner is known.
PRESENTED_HASH = "NULLIF(current_setting('app.token_hash', true), '')"
OWNED = ("oauth_grants", "oauth_codes", "oauth_tokens")


def _id_and_times() -> list[sa.Column]:
    return [
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
    ]


def _policies(table: str, presented: str | None) -> None:
    read = f"user_id = {CURRENT_USER_ID} OR kh_is_job()"
    if presented:
        read += f" OR {presented} = {PRESENTED_HASH}"
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {table}_read ON {table} FOR SELECT USING ({read})")
    op.execute(
        f"CREATE POLICY {table}_add ON {table} FOR INSERT WITH CHECK (user_id = {CURRENT_USER_ID})"
    )
    op.execute(
        f"CREATE POLICY {table}_change ON {table} FOR UPDATE "
        f"USING (user_id = {CURRENT_USER_ID}) WITH CHECK (user_id = {CURRENT_USER_ID})"
    )
    op.execute(
        f"CREATE POLICY {table}_remove ON {table} FOR DELETE "
        f"USING (user_id = {CURRENT_USER_ID} OR kh_is_job())"
    )


def upgrade() -> None:
    op.create_table(
        "oauth_clients",
        sa.Column("client_id", sa.String(length=64), nullable=False),
        sa.Column("client_name", sa.String(length=60), nullable=False),
        sa.Column("redirect_uris", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        *_id_and_times(),
        sa.CheckConstraint(
            "jsonb_typeof(redirect_uris) = 'array' "
            "AND jsonb_array_length(redirect_uris) BETWEEN 1 AND 10",
            name=op.f("ck_oauth_clients_redirect_uris_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_oauth_clients")),
        sa.UniqueConstraint("client_id", name=op.f("uq_oauth_clients_client_id")),
    )
    op.create_index(op.f("ix_oauth_clients_last_used_at"), "oauth_clients", ["last_used_at"])
    op.create_index(op.f("ix_oauth_clients_created_at"), "oauth_clients", ["created_at"])

    op.create_table(
        "oauth_grants",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("scopes", postgresql.ARRAY(sa.String(length=20)), nullable=False),
        sa.Column("resource", sa.String(length=300), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        *_id_and_times(),
        sa.CheckConstraint(
            "cardinality(scopes) >= 1 AND scopes <@ "
            "ARRAY['tracker:read', 'tracker:write', 'board:write']::varchar[]",
            name=op.f("ck_oauth_grants_scopes_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_oauth_grants_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["client_id"],
            ["oauth_clients.id"],
            name=op.f("fk_oauth_grants_client_id_oauth_clients"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_oauth_grants")),
        # One connection per app per person; also lets codes and tokens prove
        # they belong to their grant's owner.
        sa.UniqueConstraint("user_id", "client_id", name="uq_oauth_grants_user_client"),
        sa.UniqueConstraint("id", "user_id", name="uq_oauth_grants_id_user_id"),
    )
    op.create_index(op.f("ix_oauth_grants_client_id"), "oauth_grants", ["client_id"])
    op.create_index(op.f("ix_oauth_grants_expires_at"), "oauth_grants", ["expires_at"])

    op.create_table(
        "oauth_codes",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("redirect_uri", sa.String(length=512), nullable=False),
        sa.Column("code_challenge", sa.String(length=43), nullable=False),
        sa.Column("scopes", postgresql.ARRAY(sa.String(length=20)), nullable=False),
        sa.Column("resource", sa.String(length=300), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("grant_id", sa.Uuid(), nullable=True),
        *_id_and_times(),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_oauth_codes_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["client_id"],
            ["oauth_clients.id"],
            name=op.f("fk_oauth_codes_client_id_oauth_clients"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["grant_id", "user_id"],
            ["oauth_grants.id", "oauth_grants.user_id"],
            name="fk_oauth_codes_grant_owner",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_oauth_codes")),
        sa.UniqueConstraint("code_hash", name=op.f("uq_oauth_codes_code_hash")),
    )
    for column in ("user_id", "client_id", "grant_id", "expires_at"):
        op.create_index(op.f(f"ix_oauth_codes_{column}"), "oauth_codes", [column])

    op.create_table(
        "oauth_tokens",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("grant_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        *_id_and_times(),
        sa.CheckConstraint(
            "kind IN ('access', 'refresh')", name=op.f("ck_oauth_tokens_kind_valid")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_oauth_tokens_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["grant_id", "user_id"],
            ["oauth_grants.id", "oauth_grants.user_id"],
            name="fk_oauth_tokens_grant_owner",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_oauth_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_oauth_tokens_token_hash")),
    )
    for column in ("user_id", "grant_id", "expires_at"):
        op.create_index(op.f(f"ix_oauth_tokens_{column}"), "oauth_tokens", [column])

    # Column grants: a registered name or redirect URI, and a grant's scopes,
    # owner and audience, can never be changed by the app after the insert.
    op.execute(f"GRANT SELECT, INSERT, DELETE ON oauth_clients, {', '.join(OWNED)} TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (last_used_at, updated_at) ON oauth_clients TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (last_used_at, expires_at, updated_at) ON oauth_grants TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (used_at, grant_id, updated_at) ON oauth_codes TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (used_at, updated_at) ON oauth_tokens TO {APP_ROLE}")

    _policies("oauth_grants", None)
    _policies("oauth_codes", "code_hash")
    _policies("oauth_tokens", "token_hash")


def downgrade() -> None:
    # Policies, indexes and grants go with their tables.
    op.drop_table("oauth_tokens")
    op.drop_table("oauth_codes")
    op.drop_table("oauth_grants")
    op.drop_table("oauth_clients")
