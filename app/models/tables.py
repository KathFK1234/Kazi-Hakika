import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ColumnElement,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    and_,
    case,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Timestamps, UUIDPk

STAGES = ("saved", "applied", "screening", "interview", "offer", "rejected", "withdrawn")
SOURCES = ("own", "board")
NOTES_MAX = 5000
TAGS_MAX = 5
TAG_PATTERN = "[a-z0-9][a-z0-9-]{0,29}"


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class User(UUIDPk, Timestamps, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("handle ~ '^[a-z0-9_-]{3,30}$'", name="handle_format"),
        CheckConstraint(
            "checkin_interval_weeks IS NULL OR checkin_interval_weeks IN (4, 6, 8)",
            name="checkin_interval_valid",
        ),
        CheckConstraint(
            "weekly_target IS NULL OR weekly_target BETWEEN 1 AND 20", name="weekly_target_range"
        ),
    )

    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    handle: Mapped[str] = mapped_column(String(30), unique=True)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reminder_opt_in: Mapped[bool] = mapped_column(Boolean, server_default=true(), default=True)
    # The daily job sends at most one digest per user per day.
    last_digest_on: Mapped[date | None] = mapped_column(Date)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set only by the owner from ADMIN_EMAILS (app.admins); the app role has no
    # INSERT/UPDATE privilege on this column, so no Python default is sent.
    is_admin: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # A post of theirs has been up on the board, with this handle. Set only by
    # a trigger there; the app role can't write it.
    handle_shown: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # Dira check-ins: all off (NULL) by default.
    checkin_interval_weeks: Mapped[int | None] = mapped_column(SmallInteger)
    next_checkin_on: Mapped[date | None] = mapped_column(Date)
    last_checkin_email_on: Mapped[date | None] = mapped_column(Date)
    weekly_target: Mapped[int | None] = mapped_column(SmallInteger)


class HandleBlock(Base):
    """A deleted account's handle nobody may choose yet (forced RLS): a keyed
    code of the handle and the day it ends, and nothing about who it was."""

    __tablename__ = "handle_blocks"
    __table_args__ = (CheckConstraint("code ~ '^[0-9a-f]{64}$'", name="code_format"),)

    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    until: Mapped[date] = mapped_column(Date, index=True)


class Application(UUIDPk, Timestamps, Base):
    __tablename__ = "applications"
    __table_args__ = (
        CheckConstraint(_in("stage", STAGES), name="stage_valid"),
        CheckConstraint(_in("source", SOURCES), name="source_valid"),
        CheckConstraint(f"char_length(notes) <= {NOTES_MAX}", name="notes_length"),
        CheckConstraint(
            f"cardinality(tags) <= {TAGS_MAX} AND array_to_string(tags, ',') ~ "
            f"'^({TAG_PATTERN}(,{TAG_PATTERN})*)?$'",
            name="tags_valid",
        ),
        # Lets stage_events prove an event belongs to its application's owner.
        UniqueConstraint("id", "user_id", name="uq_applications_id_user_id"),
        # user_id leads both, so they also serve plain user_id lookups.
        Index("ix_applications_user_id_stage", "user_id", "stage"),
        Index("ix_applications_user_id_deadline", "user_id", "deadline"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role_title: Mapped[str] = mapped_column(String(200))
    company_name: Mapped[str] = mapped_column(String(200))
    job_url: Mapped[str | None] = mapped_column(String(2048))
    source: Mapped[str] = mapped_column(String(10), server_default="own", default="own")
    board_role_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("board_roles.id", ondelete="SET NULL"), index=True
    )
    stage: Mapped[str] = mapped_column(String(20), server_default="saved", default="saved")
    deadline: Mapped[date | None] = mapped_column(Date)
    applied_on: Mapped[date | None] = mapped_column(Date)
    salary_note: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str] = mapped_column(Text, server_default="", default="")
    tags: Mapped[list[str]] = mapped_column(
        ARRAY(String(30)), server_default=text("'{}'::varchar[]"), default=list
    )

    events: Mapped[list[StageEvent]] = relationship(
        back_populates="application",
        foreign_keys="[StageEvent.application_id, StageEvent.user_id]",
        order_by="StageEvent.at",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class StageEvent(UUIDPk, Timestamps, Base):
    __tablename__ = "stage_events"
    __table_args__ = (
        CheckConstraint(
            f"from_stage IS NULL OR {_in('from_stage', STAGES)}", name="from_stage_valid"
        ),
        CheckConstraint(_in("to_stage", STAGES), name="to_stage_valid"),
        ForeignKeyConstraint(
            ["application_id", "user_id"],
            ["applications.id", "applications.user_id"],
            ondelete="CASCADE",
            name="fk_stage_events_application_owner",
        ),
    )

    application_id: Mapped[uuid.UUID] = mapped_column(index=True)
    # Copied from the application so the RLS policy needs no join.
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    from_stage: Mapped[str | None] = mapped_column(String(20))
    to_stage: Mapped[str] = mapped_column(String(20))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    application: Mapped[Application] = relationship(
        back_populates="events",
        foreign_keys="[StageEvent.application_id, StageEvent.user_id]",
        overlaps="user",
    )


class EmailBudget(Timestamps, Base):
    __tablename__ = "email_budget"
    __table_args__ = (CheckConstraint("sent_count >= 0", name="sent_count_nonnegative"),)

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    sent_count: Mapped[int] = mapped_column(Integer, server_default="0", default=0)


TOKEN_PURPOSES = ("verify_email", "reset_password")


class UserSession(UUIDPk, Timestamps, Base):
    """A signed-in browser. Only a SHA-256 of the cookie value is stored."""

    __tablename__ = "sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class AuthToken(UUIDPk, Timestamps, Base):
    """One-time email verification and password reset tokens (hashed)."""

    __tablename__ = "auth_tokens"
    __table_args__ = (CheckConstraint(_in("purpose", TOKEN_PURPOSES), name="purpose_valid"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    purpose: Mapped[str] = mapped_column(String(20))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


BOARD_STATUSES = ("verified", "unverified", "flagged", "hidden", "archived")
# What the board shows to everyone (once approved).
VISIBLE_STATUSES = ("verified", "unverified")
REPORT_REASONS = ("fee", "fake", "expired", "duplicate", "other")


class BoardRole(UUIDPk, Timestamps, Base):
    """A role someone shared. RLS: public read of approved, visible posts;
    posters see their own; only admins and the daily job change status."""

    __tablename__ = "board_roles"
    __table_args__ = (
        CheckConstraint(_in("status", BOARD_STATUSES), name="status_valid"),
        CheckConstraint("report_count >= 0", name="report_count_nonnegative"),
        CheckConstraint("jsonb_typeof(checks) = 'array'", name="checks_is_array"),
        CheckConstraint("char_length(confirmed_reason) >= 10", name="confirmed_reason_length"),
        Index("ix_board_roles_status_deadline", "status", "deadline"),
        Index("ix_board_roles_status_checked_at", "status", "checked_at"),
        Index("ix_board_roles_archived_at", "archived_at"),
        Index(
            "uq_board_roles_live_job_url",
            "job_url",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
    )

    # NULL once the poster deletes their account (shown as deleted-user).
    posted_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    company_name: Mapped[str] = mapped_column(String(200))
    job_url: Mapped[str] = mapped_column(String(2048))
    company_domain: Mapped[str] = mapped_column(String(253))
    location: Mapped[str | None] = mapped_column(String(100))
    remote: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    deadline: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12))
    checks: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )
    report_count: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    # NULL while the post waits in the admin review queue.
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When a moderator took it down; NULL when it is hidden because of reports.
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Why a moderator confirmed it, for everyone to read. A trigger lets only a
    # moderator set it, and ends it with the link, the company or a new flag.
    confirmed_reason: Mapped[str | None] = mapped_column(String(300))
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @hybrid_property
    def label(self) -> str:
        """The status everyone is shown. `status` is what the checks earned, and
        stays that: what a moderator confirmed is shown as verified only while
        the confirmation stands, and never with a red flag."""
        flagged = any(c.get("result") == "flag" for c in self.checks)
        if self.status == "unverified" and self.confirmed_reason and not flagged:
            return "verified"
        return self.status

    @label.inplace.expression
    @classmethod
    def _label_sql(cls) -> ColumnElement[str]:
        confirmed = and_(
            cls.status == "unverified",
            cls.confirmed_reason.is_not(None),
            ~cls.checks.contains([{"result": "flag"}]),
        )
        return case((confirmed, "verified"), else_=cls.status)


class Report(UUIDPk, Timestamps, Base):
    """One per user per role. A trigger keeps board_roles.report_count in step."""

    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint(_in("reason", REPORT_REASONS), name="reason_valid"),
        UniqueConstraint("board_role_id", "reported_by", name="uq_reports_role_reporter"),
    )

    board_role_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("board_roles.id", ondelete="CASCADE")
    )
    reported_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    reason: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(300))


class BoardEdit(UUIDPk, Timestamps, Base):
    """Who edited a role on the board, and when. RLS: moderators, and whoever
    made the edit. Never on board_roles, whose rows everyone can read."""

    __tablename__ = "board_edits"
    __table_args__ = (Index("ix_board_edits_role_created_at", "board_role_id", "created_at"),)

    board_role_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("board_roles.id", ondelete="CASCADE")
    )
    # NULL once that moderator deletes their account.
    edited_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class BoardConfirmation(UUIDPk, Timestamps, Base):
    """Who confirmed a role on the board, when and why, kept after it lapses.
    RLS as for board_edits. The reason in force is on board_roles."""

    __tablename__ = "board_confirmations"
    __table_args__ = (
        Index("ix_board_confirmations_role_created_at", "board_role_id", "created_at"),
    )

    board_role_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("board_roles.id", ondelete="CASCADE")
    )
    # NULL once that moderator deletes their account.
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    reason: Mapped[str] = mapped_column(String(300))


class CompanyReport(UUIDPk, Timestamps, Base):
    """One per user per company, named as on the role it was reported from.
    Only its reporter and admins see it; it never changes a role."""

    __tablename__ = "company_reports"
    __table_args__ = (
        CheckConstraint(_in("reason", REPORT_REASONS), name="reason_valid"),
        UniqueConstraint("company_key", "reported_by", name="uq_company_reports_key_reporter"),
    )

    company_key: Mapped[str] = mapped_column(String(200))
    company_name: Mapped[str] = mapped_column(String(200))
    reported_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    reason: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(300))


class DomainCheck(Timestamps, Base):
    """Cached lookups per registrable domain, kept 7 days."""

    __tablename__ = "domain_checks"

    domain: Mapped[str] = mapped_column(String(253), primary_key=True)
    registered_on: Mapped[date | None] = mapped_column(Date)
    resolves: Mapped[bool | None] = mapped_column(Boolean)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class NeaAgency(UUIDPk, Timestamps, Base):
    """Licensed employment agencies (NEAIMS list, uploaded by an admin)."""

    __tablename__ = "nea_agencies"

    name: Mapped[str] = mapped_column(String(200))
    name_key: Mapped[str] = mapped_column(String(200), unique=True)
    licence_status: Mapped[str] = mapped_column(String(40))
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


ENTRY_KINDS = ("win", "learning", "goal")


class Checkin(UUIDPk, Timestamps, Base):
    """A Dira check-in: the most private data in the app (forced RLS, never logged)."""

    __tablename__ = "checkins"
    __table_args__ = (
        CheckConstraint("char_length(ideal_role) BETWEEN 1 AND 300", name="ideal_role_length"),
        CheckConstraint(
            "char_length(excited) <= 2000 AND char_length(changed) <= 2000 "
            "AND char_length(energised) <= 1000 AND char_length(drained) <= 1000",
            name="text_lengths",
        ),
        CheckConstraint(
            "coalesce(confidence_planning, 1) BETWEEN 1 AND 5 "
            "AND coalesce(confidence_control, 1) BETWEEN 1 AND 5 "
            "AND coalesce(confidence_curiosity, 1) BETWEEN 1 AND 5 "
            "AND coalesce(confidence_action, 1) BETWEEN 1 AND 5",
            name="confidence_range",
        ),
        CheckConstraint("jsonb_typeof(roles_shown) = 'array'", name="roles_shown_is_array"),
        UniqueConstraint("user_id", "on_date", name="uq_checkins_user_id_on_date"),
        # Lets map_snapshots prove a check-in belongs to the snapshot's owner.
        UniqueConstraint("id", "user_id", name="uq_checkins_id_user_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    on_date: Mapped[date] = mapped_column(Date)
    ideal_role: Mapped[str] = mapped_column(String(300))
    excited: Mapped[str | None] = mapped_column(Text)
    energised: Mapped[str | None] = mapped_column(Text)
    drained: Mapped[str | None] = mapped_column(Text)
    changed: Mapped[str | None] = mapped_column(Text)
    confidence_planning: Mapped[int | None] = mapped_column(SmallInteger)
    confidence_control: Mapped[int | None] = mapped_column(SmallInteger)
    confidence_curiosity: Mapped[int | None] = mapped_column(SmallInteger)
    confidence_action: Mapped[int | None] = mapped_column(SmallInteger)
    # Application ids listed as reminders on the check-in page.
    roles_shown: Mapped[list[str]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )


class Entry(UUIDPk, Timestamps, Base):
    """A win, learning or goal, optionally about one of the user's applications."""

    __tablename__ = "entries"
    __table_args__ = (
        CheckConstraint(_in("kind", ENTRY_KINDS), name="kind_valid"),
        CheckConstraint("char_length(text) >= 1", name="text_not_empty"),
        CheckConstraint("done_at IS NULL OR kind = 'goal'", name="done_only_for_goals"),
        # Clears only application_id when the application goes (Postgres 15+).
        ForeignKeyConstraint(
            ["application_id", "user_id"],
            ["applications.id", "applications.user_id"],
            ondelete="SET NULL (application_id)",
            name="fk_entries_application_owner",
        ),
        Index("ix_entries_user_id_happened_on", "user_id", "happened_on"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(10))
    text: Mapped[str] = mapped_column(String(1000))
    happened_on: Mapped[date] = mapped_column(Date)
    application_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AssistantWrite(Base):
    """One change made from the chat on the tracker (forced RLS). A browser can
    send an approved call more than once; the copies find it here and change
    nothing. Hashes and an id only, never what was asked. Kept for a day."""

    __tablename__ = "assistant_writes"
    __table_args__ = (
        # Clears only application_id when the application goes (Postgres 15+).
        ForeignKeyConstraint(
            ["application_id", "user_id"],
            ["applications.id", "applications.user_id"],
            ondelete="SET NULL (application_id)",
            name="fk_assistant_writes_application_owner",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    # The tool and its arguments: a key is good for the one call it came with.
    call_hash: Mapped[str] = mapped_column(String(64))
    application_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class Invite(UUIDPk, Timestamps, Base):
    """An invite code (hashed, forced RLS): how many it lets in and until when,
    and nothing about whom."""

    __tablename__ = "invites"
    __table_args__ = (
        CheckConstraint("max_uses BETWEEN 1 AND 50", name="max_uses_range"),
        CheckConstraint("used_count BETWEEN 0 AND max_uses", name="used_count_range"),
    )

    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    max_uses: Mapped[int] = mapped_column(SmallInteger)
    used_count: Mapped[int] = mapped_column(SmallInteger, server_default="0", default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DailyCount(Timestamps, Base):
    """How often something happened on a day. Totals only (SPEC 4.4)."""

    __tablename__ = "daily_counts"
    __table_args__ = (
        CheckConstraint("count >= 0", name="count_nonnegative"),
        CheckConstraint("name ~ '^[a-z_:]+$'", name="name_format"),
    )

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, server_default="0", default=0)


MAP_CONTENTS = (
    "CASE WHEN jsonb_typeof(nodes) = 'array' AND jsonb_typeof(edges) = 'array' "
    "THEN jsonb_array_length(nodes) <= 120 AND jsonb_array_length(edges) <= 200 "
    "AND octet_length(nodes::text) + octet_length(edges::text) <= 65536 ELSE false END"
)
SUGGESTION_STATUSES = ("pending", "accepted", "dismissed")


class CareerMap(UUIDPk, Timestamps, Base):
    """A person's current Dira map (forced RLS). `version` goes up with every
    save, so one made from an old copy is refused instead of overwriting."""

    __tablename__ = "maps"
    __table_args__ = (CheckConstraint(MAP_CONTENTS, name="contents_valid"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    nodes: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    edges: Mapped[list[dict[str, str]]] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(Integer, server_default="1", default=1)


class MapSnapshot(UUIDPk, Timestamps, Base):
    """The map as it was at a check-in (forced RLS). The app role can't update
    one: there is no such grant."""

    __tablename__ = "map_snapshots"
    __table_args__ = (
        CheckConstraint(MAP_CONTENTS, name="contents_valid"),
        ForeignKeyConstraint(
            ["checkin_id", "user_id"],
            ["checkins.id", "checkins.user_id"],
            ondelete="SET NULL (checkin_id)",
            name="fk_map_snapshots_checkin_owner",
        ),
        Index("ix_map_snapshots_user_id_created_at", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    checkin_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    nodes: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    edges: Mapped[list[dict[str, str]]] = mapped_column(JSONB)


class MapSuggestion(UUIDPk, Timestamps, Base):
    """A node a connected app proposed (forced RLS). It changes no map: the
    person accepts or dismisses it in the editor."""

    __tablename__ = "map_suggestions"
    __table_args__ = (
        CheckConstraint(
            "jsonb_typeof(node) = 'object' AND octet_length(node::text) <= 2048",
            name="node_valid",
        ),
        CheckConstraint(_in("status", SUGGESTION_STATUSES), name="status_valid"),
        Index("ix_map_suggestions_user_id_status", "user_id", "status"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    node: Mapped[dict[str, Any]] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(10), server_default="pending", default="pending")


# Dira's: offered, and their tools there, only while Dira is on.
COMPASS_SCOPES = ("compass:read", "compass:write")
OAUTH_SCOPES = ("tracker:read", "tracker:write", "board:write", *COMPASS_SCOPES)
OAUTH_TOKEN_KINDS = ("access", "refresh")


class OAuthClient(UUIDPk, Timestamps, Base):
    """An outside app that registered itself (open registration, so every
    field is untrusted). Holds no personal data and no secret: public clients
    with PKCE only. The app role may only change last_used_at."""

    __tablename__ = "oauth_clients"
    __table_args__ = (
        CheckConstraint(
            "jsonb_typeof(redirect_uris) = 'array' "
            "AND jsonb_array_length(redirect_uris) BETWEEN 1 AND 10",
            name="redirect_uris_valid",
        ),
        Index("ix_oauth_clients_created_at", "created_at"),
    )

    client_id: Mapped[str] = mapped_column(String(64), unique=True)
    client_name: Mapped[str] = mapped_column(String(60))
    redirect_uris: Mapped[list[str]] = mapped_column(JSONB)
    # NULL until someone approves it; unused clients are removed after a day.
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class OAuthGrant(UUIDPk, Timestamps, Base):
    """A connected app: what one person allowed one client to do (forced RLS).
    Deleting it deletes its codes and tokens, which is how access is revoked."""

    __tablename__ = "oauth_grants"
    __table_args__ = (
        CheckConstraint(
            f"cardinality(scopes) >= 1 AND scopes <@ ARRAY[{', '.join(map(repr, OAUTH_SCOPES))}]"
            "::varchar[]",
            name="scopes_valid",
        ),
        UniqueConstraint("user_id", "client_id", name="uq_oauth_grants_user_client"),
        UniqueConstraint("id", "user_id", name="uq_oauth_grants_id_user_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    client_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("oauth_clients.id", ondelete="CASCADE"), index=True
    )
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String(20)))
    # Audience: tokens work only at this MCP endpoint.
    resource: Mapped[str] = mapped_column(String(300))
    # When the newest refresh token runs out.
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OAuthCode(UUIDPk, Timestamps, Base):
    """A single-use authorization code (hashed, forced RLS)."""

    __tablename__ = "oauth_codes"
    __table_args__ = (
        ForeignKeyConstraint(
            ["grant_id", "user_id"],
            ["oauth_grants.id", "oauth_grants.user_id"],
            ondelete="CASCADE",
            name="fk_oauth_codes_grant_owner",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    client_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("oauth_clients.id", ondelete="CASCADE"), index=True
    )
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    redirect_uri: Mapped[str] = mapped_column(String(512))
    code_challenge: Mapped[str] = mapped_column(String(43))
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String(20)))
    resource: Mapped[str] = mapped_column(String(300))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # What it was exchanged for, so a replayed code can revoke it.
    grant_id: Mapped[uuid.UUID | None] = mapped_column(index=True)


class OAuthToken(UUIDPk, Timestamps, Base):
    """An access or refresh token (hashed, forced RLS). A used refresh token
    stays a while so presenting it again is noticed and revokes the grant."""

    __tablename__ = "oauth_tokens"
    __table_args__ = (
        CheckConstraint(_in("kind", OAUTH_TOKEN_KINDS), name="kind_valid"),
        ForeignKeyConstraint(
            ["grant_id", "user_id"],
            ["oauth_grants.id", "oauth_grants.user_id"],
            ondelete="CASCADE",
            name="fk_oauth_tokens_grant_owner",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    grant_id: Mapped[uuid.UUID] = mapped_column(index=True)
    kind: Mapped[str] = mapped_column(String(10))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
