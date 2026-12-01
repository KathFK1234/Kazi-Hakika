"""Dira maps: the current map, read-only snapshots and suggestions (Phase 3c)

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-01 17:00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0009"
down_revision: str | Sequence[str] | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "kazi_app"
CURRENT_USER_ID = "NULLIF(current_setting('app.user_id', true), '')::uuid"
TABLES = ("maps", "map_snapshots", "map_suggestions")
# The app keeps each map within 32 KB; stored as JSONB it prints a little
# longer, so this is only the backstop. CASE, because AND may evaluate either
# side first and the length of something that isn't an array is an error.
CONTENTS = (
    "CASE WHEN jsonb_typeof(nodes) = 'array' AND jsonb_typeof(edges) = 'array' "
    "THEN jsonb_array_length(nodes) <= 120 AND jsonb_array_length(edges) <= 200 "
    "AND octet_length(nodes::text) + octet_length(edges::text) <= 65536 ELSE false END"
)


def _base() -> list[sa.Column]:
    return [
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
    ]


def _contents() -> list[sa.Column]:
    return [
        sa.Column("nodes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("edges", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    ]


def _owner(table: str) -> list[sa.Constraint]:
    return [
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f(f"fk_{table}_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    ]


def upgrade() -> None:
    # Lets a snapshot prove its check-in belongs to the same person.
    op.create_unique_constraint("uq_checkins_id_user_id", "checkins", ["id", "user_id"])

    op.create_table(
        "maps",
        *_base(),
        *_contents(),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.CheckConstraint(CONTENTS, name=op.f("ck_maps_contents_valid")),
        *_owner("maps"),
        sa.UniqueConstraint("user_id", name=op.f("uq_maps_user_id")),
    )
    op.create_table(
        "map_snapshots",
        *_base(),
        *_contents(),
        sa.Column("checkin_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(CONTENTS, name=op.f("ck_map_snapshots_contents_valid")),
        *_owner("map_snapshots"),
    )
    # The snapshot keeps its owner when its check-in is deleted: only
    # checkin_id is cleared (Postgres 15+ column list).
    op.execute(
        "ALTER TABLE map_snapshots ADD CONSTRAINT fk_map_snapshots_checkin_owner "
        "FOREIGN KEY (checkin_id, user_id) REFERENCES checkins (id, user_id) "
        "ON DELETE SET NULL (checkin_id)"
    )
    op.create_index(
        "ix_map_snapshots_user_id_created_at", "map_snapshots", ["user_id", "created_at"]
    )
    op.create_index(op.f("ix_map_snapshots_checkin_id"), "map_snapshots", ["checkin_id"])
    op.create_table(
        "map_suggestions",
        *_base(),
        sa.Column("node", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="pending", nullable=False),
        sa.CheckConstraint(
            "jsonb_typeof(node) = 'object' AND octet_length(node::text) <= 2048",
            name=op.f("ck_map_suggestions_node_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'dismissed')",
            name=op.f("ck_map_suggestions_status_valid"),
        ),
        *_owner("map_suggestions"),
    )
    op.create_index(
        "ix_map_suggestions_user_id_status", "map_suggestions", ["user_id", "status"]
    )

    # Column grants: a snapshot can never be changed, and of a suggestion only
    # its status can.
    op.execute(f"GRANT SELECT, INSERT, DELETE ON {', '.join(TABLES)} TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (nodes, edges, version, updated_at) ON maps TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (status, updated_at) ON map_suggestions TO {APP_ROLE}")
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_owner ON {table} USING (user_id = {CURRENT_USER_ID}) "
            f"WITH CHECK (user_id = {CURRENT_USER_ID})"
        )


def downgrade() -> None:
    # Policies, indexes and grants go with their tables.
    for table in reversed(TABLES):
        op.drop_table(table)
    op.drop_constraint("uq_checkins_id_user_id", "checkins", type_="unique")
