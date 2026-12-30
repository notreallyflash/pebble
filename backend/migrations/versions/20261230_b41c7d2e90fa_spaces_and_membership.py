"""M4 foundation: profiles, spaces, memberships, invitations, audit log and their RLS.

Revision ID: b41c7d2e90fa
Revises: 7c1f0b9a52de
Create Date: 2026-12-30

Design: docs/architecture/database-design.md and transition record §5.6 and §5.7.

* **RLS on every table**, one policy per permitted command; anything without a policy is
  denied. The runtime role gets only the privileges the M4 operations need.
* **SECURITY DEFINER helpers** answer narrow yes/no questions about the *current* identity
  (``app.current_user_id()``) that a policy cannot answer itself without recursion, or return
  the few fields a member or invitee may see. ``app.register_profile`` and
  ``app.purge_unused_profiles`` exist because the background worker, which registers and
  purges accounts, has no request identity.
* ``citext`` comparisons inside functions name the operator (``OPERATOR(public.=)``): with an
  empty ``search_path`` a plain ``=`` would silently compare as case-sensitive ``text``.
* **Joining** (``app.may_join``) is possible only in the transaction that accepts the
  invitation: ``responded_at`` must equal the transaction's ``now()``. An old accepted
  invitation therefore never lets a removed member back in.
* Nothing in ``app`` references ``app_auth`` (T3 correction D). Existing accounts get a profile.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from alembic import op
from sqlalchemy import Connection, text

revision: str = "b41c7d2e90fa"
down_revision: str | Sequence[str] | None = "7c1f0b9a52de"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OWNER: Final = "pebble_owner"
RUNTIME: Final = "pebble_backend"

_TABLES: Final = (
    """
    CREATE TABLE app.profiles (
        id uuid PRIMARY KEY,
        display_name text,
        preferred_display_currency text,
        status text NOT NULL DEFAULT 'active',
        deleted_at timestamptz,
        version integer NOT NULL DEFAULT 1,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT profiles_display_name_check CHECK (
            pg_catalog.char_length(display_name) BETWEEN 1 AND 100
        ),
        CONSTRAINT profiles_currency_check CHECK (preferred_display_currency ~ '^[A-Z]{3}$'),
        CONSTRAINT profiles_status_check CHECK (status IN ('active', 'deleted')),
        CONSTRAINT profiles_deleted_check CHECK (
            (status = 'deleted') = (deleted_at IS NOT NULL)
            AND (status = 'active' OR display_name IS NULL)
        ),
        CONSTRAINT profiles_version_check CHECK (version >= 1)
    )
    """,
    """
    CREATE TABLE app.spaces (
        id uuid PRIMARY KEY,
        type text NOT NULL,
        name text NOT NULL,
        primary_currency char(3) NOT NULL,
        created_by uuid NOT NULL REFERENCES app.profiles (id),
        updated_by uuid REFERENCES app.profiles (id),
        archived_at timestamptz,
        archived_by uuid REFERENCES app.profiles (id),
        version integer NOT NULL DEFAULT 1,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        client_request_id uuid,
        client_request_hash bytea,
        CONSTRAINT spaces_type_check CHECK (type IN ('personal', 'family')),
        CONSTRAINT spaces_name_check CHECK (pg_catalog.char_length(name) BETWEEN 1 AND 100),
        CONSTRAINT spaces_currency_check CHECK (primary_currency ~ '^[A-Z]{3}$'),
        CONSTRAINT spaces_archived_check CHECK (
            (archived_at IS NULL) = (archived_by IS NULL)
            AND (type = 'family' OR archived_at IS NULL)
        ),
        CONSTRAINT spaces_version_check CHECK (version >= 1),
        CONSTRAINT spaces_client_request_check CHECK (
            (client_request_id IS NULL) = (client_request_hash IS NULL)
            AND (client_request_id IS NULL) = (type = 'personal')
            AND (client_request_hash IS NULL OR pg_catalog.octet_length(client_request_hash) = 32)
        ),
        CONSTRAINT spaces_client_request_key UNIQUE (created_by, client_request_id)
    )
    """,
    """
    CREATE TABLE app.space_members (
        space_id uuid NOT NULL REFERENCES app.spaces (id),
        profile_id uuid NOT NULL REFERENCES app.profiles (id),
        role text NOT NULL,
        status text NOT NULL DEFAULT 'active',
        joined_at timestamptz NOT NULL DEFAULT now(),
        ended_at timestamptz,
        ended_by uuid REFERENCES app.profiles (id),
        CONSTRAINT space_members_pkey PRIMARY KEY (space_id, profile_id),
        CONSTRAINT space_members_role_check CHECK (role IN ('owner', 'member')),
        CONSTRAINT space_members_status_check CHECK (status IN ('active', 'left', 'removed')),
        CONSTRAINT space_members_ended_check CHECK (
            (status = 'active') = (ended_at IS NULL)
            AND (ended_by IS NULL OR status <> 'active')
        )
    )
    """,
    """
    CREATE TABLE app.invitations (
        id uuid PRIMARY KEY,
        space_id uuid NOT NULL REFERENCES app.spaces (id),
        invited_email public.citext NOT NULL,
        token_hash bytea NOT NULL,
        invited_by uuid NOT NULL REFERENCES app.profiles (id),
        status text NOT NULL DEFAULT 'pending',
        created_at timestamptz NOT NULL DEFAULT now(),
        expires_at timestamptz NOT NULL,
        responded_at timestamptz,
        accepted_profile_id uuid REFERENCES app.profiles (id),
        client_request_id uuid NOT NULL,
        client_request_hash bytea NOT NULL,
        CONSTRAINT invitations_email_check CHECK (
            pg_catalog.length(invited_email::text) <= 254
            AND invited_email::text ~ '^[^[:space:]@]+@[^[:space:]@]+$'
        ),
        CONSTRAINT invitations_token_hash_key UNIQUE (token_hash),
        CONSTRAINT invitations_token_hash_check CHECK (pg_catalog.octet_length(token_hash) = 32),
        CONSTRAINT invitations_status_check CHECK (
            status IN ('pending', 'accepted', 'declined', 'revoked', 'expired')
        ),
        CONSTRAINT invitations_expiry_check CHECK (expires_at > created_at),
        CONSTRAINT invitations_response_check CHECK (
            (status IN ('accepted', 'declined')) = (responded_at IS NOT NULL)
            AND (status = 'accepted') = (accepted_profile_id IS NOT NULL)
        ),
        CONSTRAINT invitations_client_request_hash_check CHECK (
            pg_catalog.octet_length(client_request_hash) = 32
        ),
        CONSTRAINT invitations_client_request_key UNIQUE (invited_by, client_request_id)
    )
    """,
    """
    CREATE TABLE app.audit_log (
        id uuid PRIMARY KEY,
        space_id uuid NOT NULL REFERENCES app.spaces (id),
        entity_type text NOT NULL,
        entity_id uuid NOT NULL,
        action text NOT NULL,
        actor_type text NOT NULL,
        actor_profile_id uuid REFERENCES app.profiles (id),
        occurred_at timestamptz NOT NULL DEFAULT now(),
        changed_fields text[],
        before jsonb,
        after jsonb,
        request_metadata jsonb,
        CONSTRAINT audit_log_entity_type_check CHECK (entity_type ~ '^[a-z_]{1,40}$'),
        CONSTRAINT audit_log_action_check CHECK (action ~ '^[a-z_]{1,40}$'),
        CONSTRAINT audit_log_actor_type_check CHECK (actor_type IN ('user', 'system')),
        CONSTRAINT audit_log_actor_check CHECK (
            (actor_type = 'user') = (actor_profile_id IS NOT NULL)
        )
    )
    """,
)

_INDEXES: Final = (
    "CREATE UNIQUE INDEX spaces_one_personal_key ON app.spaces (created_by)"
    " WHERE type = 'personal'",
    "CREATE UNIQUE INDEX space_members_one_owner_key ON app.space_members (space_id)"
    " WHERE role = 'owner' AND status = 'active'",
    "CREATE INDEX space_members_profile_active_idx ON app.space_members (profile_id)"
    " WHERE status = 'active'",
    "CREATE UNIQUE INDEX invitations_one_pending_key ON app.invitations (space_id, invited_email)"
    " WHERE status = 'pending'",
    "CREATE INDEX audit_log_space_time_idx ON app.audit_log (space_id, occurred_at DESC)",
)

# signature: (returns, volatility, body). LANGUAGE sql, SECURITY DEFINER, empty search_path.
_FUNCTIONS: Final[dict[str, tuple[str, str, str]]] = {
    # ---- questions about the current identity
    "app.is_active_member(p_space_id uuid)": (
        "boolean",
        "STABLE",
        """
        SELECT EXISTS (
            SELECT 1 FROM app.space_members AS m
            WHERE m.space_id = p_space_id AND m.profile_id = app.current_user_id()
              AND m.status = 'active'
        )
        """,
    ),
    "app.member_role(p_space_id uuid)": (
        "text",
        "STABLE",
        """
        SELECT m.role FROM app.space_members AS m
        WHERE m.space_id = p_space_id AND m.profile_id = app.current_user_id()
          AND m.status = 'active'
        """,
    ),
    "app.is_new_own_space(p_space_id uuid)": (
        "boolean",
        "STABLE",
        """
        SELECT EXISTS (
            SELECT 1 FROM app.spaces AS s
            WHERE s.id = p_space_id AND s.created_by = app.current_user_id()
              AND NOT EXISTS (SELECT 1 FROM app.space_members AS m WHERE m.space_id = s.id)
        )
        """,
    ),
    "app.is_invitee(p_email public.citext)": (
        "boolean",
        "STABLE",
        """
        SELECT EXISTS (
            SELECT 1 FROM app_auth.accounts AS a
            WHERE a.id = app.current_user_id() AND a.status = 'active'
              AND a.email_verified_at IS NOT NULL AND a.email OPERATOR(public.=) p_email
        )
        """,
    ),
    "app.is_invited_to(p_space_id uuid)": (
        "boolean",
        "STABLE",
        """
        SELECT EXISTS (
            SELECT 1 FROM app.invitations AS i
            WHERE i.space_id = p_space_id AND app.is_invitee(i.invited_email)
        )
        """,
    ),
    "app.may_join(p_space_id uuid)": (
        "boolean",
        "STABLE",
        """
        SELECT EXISTS (
            SELECT 1 FROM app.invitations AS i JOIN app.spaces AS s ON s.id = i.space_id
            WHERE i.space_id = p_space_id AND i.status = 'accepted'
              AND i.accepted_profile_id = app.current_user_id()
              AND i.responded_at = pg_catalog.now()
              AND s.type = 'family' AND s.archived_at IS NULL
        )
        """,
    ),
    # ---- the few fields a member or an invitee may see
    "app.list_space_members(p_space_id uuid)": (
        "TABLE (profile_id uuid, display_name text, role text, joined_at timestamptz)",
        "STABLE",
        """
        SELECT m.profile_id, p.display_name, m.role, m.joined_at
        FROM app.space_members AS m JOIN app.profiles AS p ON p.id = m.profile_id
        WHERE m.space_id = p_space_id AND m.status = 'active'
          AND app.is_active_member(p_space_id)
        """,
    ),
    "app.invitation_exists(p_token_hash bytea)": (
        "boolean",
        "STABLE",
        "SELECT EXISTS (SELECT 1 FROM app.invitations AS i WHERE i.token_hash = p_token_hash)",
    ),
    "app.invitation_preview(p_invitation_id uuid)": (
        "TABLE (space_name text, invited_by_name text)",
        "STABLE",
        """
        SELECT s.name, p.display_name
        FROM app.invitations AS i
        JOIN app.spaces AS s ON s.id = i.space_id
        JOIN app.profiles AS p ON p.id = i.invited_by
        WHERE i.id = p_invitation_id AND app.is_invitee(i.invited_email)
        """,
    ),
    # ---- account lifecycle, for the background worker (no request identity)
    "app.register_profile(p_account_id uuid)": (
        "void",
        "VOLATILE",
        """
        INSERT INTO app.profiles (id)
        SELECT a.id FROM app_auth.accounts AS a WHERE a.id = p_account_id
        ON CONFLICT (id) DO NOTHING
        """,
    ),
    "app.purge_unused_profiles(p_account_ids uuid[])": (
        "void",
        "VOLATILE",
        """
        DELETE FROM app.profiles AS p
        WHERE p.id = ANY (p_account_ids) AND p.status = 'active'
          AND NOT EXISTS (SELECT 1 FROM app_auth.accounts AS a WHERE a.id = p.id)
          AND NOT EXISTS (SELECT 1 FROM app.space_members AS m WHERE m.profile_id = p.id)
        """,
    ),
}

# Trigger functions; never granted (PostgreSQL does not check EXECUTE when a trigger fires).
_CHECK_MEMBERSHIP: Final = """
CREATE FUNCTION app.check_space_membership() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $function$
DECLARE
    v_space_id uuid;
    v_space record;
    v_owners bigint;
    v_members bigint;
BEGIN
    IF TG_TABLE_NAME = 'spaces' THEN
        v_space_id := NEW.id;
    ELSIF TG_OP = 'DELETE' THEN
        v_space_id := OLD.space_id;
    ELSE
        v_space_id := NEW.space_id;
    END IF;
    SELECT s.type, s.created_by INTO v_space FROM app.spaces AS s WHERE s.id = v_space_id;
    IF NOT FOUND THEN
        RETURN NULL;  -- the space itself was deleted
    END IF;
    SELECT pg_catalog.count(*) FILTER (
               WHERE m.role = 'owner' AND m.status = 'active'
                 AND (v_space.type = 'family' OR m.profile_id = v_space.created_by)
           ),
           pg_catalog.count(*)
      INTO v_owners, v_members
      FROM app.space_members AS m WHERE m.space_id = v_space_id;
    IF v_owners <> 1 THEN
        RAISE EXCEPTION 'a space must have exactly one active owner' USING ERRCODE = '23514';
    END IF;
    IF v_space.type = 'personal' AND v_members <> 1 THEN
        RAISE EXCEPTION 'a personal space has exactly one member' USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END
$function$
"""

_CHECK_INVITATION: Final = """
CREATE FUNCTION app.check_invitation_space() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $function$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM app.spaces AS s
        WHERE s.id = NEW.space_id AND s.type = 'family' AND s.archived_at IS NULL
    ) THEN
        RAISE EXCEPTION 'invitations need an active family space' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$function$
"""

_TRIGGERS: Final = (
    "CREATE CONSTRAINT TRIGGER spaces_membership_check AFTER INSERT ON app.spaces"
    " DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION app.check_space_membership()",
    "CREATE CONSTRAINT TRIGGER space_members_membership_check"
    " AFTER INSERT OR UPDATE OR DELETE ON app.space_members"
    " DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION app.check_space_membership()",
    "CREATE TRIGGER invitations_space_check BEFORE INSERT ON app.invitations"
    " FOR EACH ROW EXECUTE FUNCTION app.check_invitation_space()",
)

# table: (table privileges, columns the runtime may UPDATE)
GRANTS: Final[dict[str, tuple[tuple[str, ...], tuple[str, ...]]]] = {
    "profiles": (
        ("SELECT",),
        ("display_name", "preferred_display_currency", "version", "updated_at"),
    ),
    "spaces": (("SELECT", "INSERT"), ()),
    "space_members": (
        ("SELECT", "INSERT"),
        ("status", "joined_at", "ended_at", "ended_by"),
    ),
    "invitations": (
        ("SELECT", "INSERT"),
        ("token_hash", "status", "responded_at", "accepted_profile_id"),
    ),
    "audit_log": (("INSERT",), ()),
}

_POLICIES: Final = (
    # Own profile only. Other members' names come from app.list_space_members.
    "CREATE POLICY profiles_select ON app.profiles FOR SELECT TO pebble_backend"
    " USING (id = app.current_user_id())",
    "CREATE POLICY profiles_update ON app.profiles FOR UPDATE TO pebble_backend"
    " USING (id = app.current_user_id() AND status = 'active')"
    " WITH CHECK (id = app.current_user_id() AND status = 'active')",
    "CREATE POLICY spaces_select ON app.spaces FOR SELECT TO pebble_backend"
    " USING (app.is_active_member(id))",
    "CREATE POLICY spaces_insert ON app.spaces FOR INSERT TO pebble_backend"
    " WITH CHECK (created_by = app.current_user_id() AND archived_at IS NULL)",
    # Own rows stay visible after they end, so that a former member can rejoin.
    "CREATE POLICY space_members_select ON app.space_members FOR SELECT TO pebble_backend"
    " USING (profile_id = app.current_user_id() OR app.is_active_member(space_id))",
    # Yourself only: as Owner of the space you are creating, or as an accepted invitee.
    "CREATE POLICY space_members_insert ON app.space_members FOR INSERT TO pebble_backend"
    " WITH CHECK (profile_id = app.current_user_id() AND status = 'active' AND ("
    "(role = 'owner' AND app.is_new_own_space(space_id))"
    " OR (role = 'member' AND app.may_join(space_id))))",
    "CREATE POLICY space_members_rejoin ON app.space_members FOR UPDATE TO pebble_backend"
    " USING (profile_id = app.current_user_id() AND status <> 'active')"
    " WITH CHECK (profile_id = app.current_user_id() AND status = 'active'"
    " AND role = 'member' AND app.may_join(space_id))",
    "CREATE POLICY invitations_select ON app.invitations FOR SELECT TO pebble_backend"
    " USING (app.member_role(space_id) = 'owner' OR app.is_invitee(invited_email))",
    "CREATE POLICY invitations_insert ON app.invitations FOR INSERT TO pebble_backend"
    " WITH CHECK (invited_by = app.current_user_id() AND status = 'pending'"
    " AND app.member_role(space_id) = 'owner')",
    # Only a pending invitation ever changes. (Permissive policies: each has its own check.)
    "CREATE POLICY invitations_owner_update ON app.invitations FOR UPDATE TO pebble_backend"
    " USING (status = 'pending' AND app.member_role(space_id) = 'owner')"
    " WITH CHECK (app.member_role(space_id) = 'owner' AND (status IN ('pending', 'revoked')"
    " OR (status = 'expired' AND expires_at <= pg_catalog.now())))",
    "CREATE POLICY invitations_invitee_update ON app.invitations FOR UPDATE TO pebble_backend"
    " USING (status = 'pending' AND app.is_invitee(invited_email))"
    " WITH CHECK (app.is_invitee(invited_email) AND expires_at > pg_catalog.now()"
    " AND responded_at = pg_catalog.now() AND (status = 'declined'"
    " OR (status = 'accepted' AND accepted_profile_id = app.current_user_id())))",
    # Insert-only. The invitee is not a member yet (or never becomes one) when responding.
    "CREATE POLICY audit_log_insert ON app.audit_log FOR INSERT TO pebble_backend"
    " WITH CHECK (app.current_user_id() IS NOT NULL"
    " AND (actor_type = 'system' OR actor_profile_id = app.current_user_id())"
    " AND (app.is_active_member(space_id) OR app.is_invited_to(space_id)))",
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    bind = op.get_bind()
    _assert_preconditions(bind)

    for statement in (*_TABLES, *_INDEXES):
        op.execute(statement)
    for signature, (returns, volatility, body) in _FUNCTIONS.items():
        op.execute(
            f"CREATE FUNCTION {signature} RETURNS {returns} LANGUAGE sql {volatility}"
            f" SECURITY DEFINER SET search_path = '' AS $function${body}$function$"
        )
        name = _callable(signature)
        op.execute(f"REVOKE ALL ON FUNCTION {name} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {name} TO {RUNTIME}")
    op.execute(_CHECK_MEMBERSHIP)
    op.execute(_CHECK_INVITATION)
    op.execute("REVOKE ALL ON FUNCTION app.check_space_membership() FROM PUBLIC")
    op.execute("REVOKE ALL ON FUNCTION app.check_invitation_space() FROM PUBLIC")
    for statement in _TRIGGERS:
        op.execute(statement)

    for table, (privileges, update_columns) in GRANTS.items():
        op.execute(f"ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON TABLE app.{table} FROM PUBLIC")
        op.execute(f"REVOKE ALL ON TABLE app.{table} FROM {RUNTIME}")
        op.execute(f"GRANT {', '.join(privileges)} ON TABLE app.{table} TO {RUNTIME}")
        if update_columns:
            op.execute(
                f"GRANT UPDATE ({', '.join(update_columns)}) ON TABLE app.{table} TO {RUNTIME}"
            )
    for statement in _POLICIES:
        op.execute(statement)

    # Accounts registered before M4 (T3 created the account only).
    op.execute("INSERT INTO app.profiles (id) SELECT a.id FROM app_auth.accounts AS a")

    _assert_postconditions(bind)


def downgrade() -> None:
    raise NotImplementedError("Pebble migrations are forward-only; write a new revision.")


def _callable(signature: str) -> str:
    """``app.f(p_a uuid)`` as GRANT needs it: ``app.f(uuid)`` (every function takes one)."""
    name, _, argument = signature.rstrip(")").partition("(")
    return f"{name}({argument.split(' ', 1)[1]})"


def _assert_preconditions(bind: Connection) -> None:
    identity = bind.execute(text("SELECT current_user, session_user")).one()
    if tuple(identity) != (OWNER, OWNER):
        raise RuntimeError(f"this revision must run as {OWNER}, not {tuple(identity)}")
    existing = bind.execute(
        text(
            "SELECT count(*) FROM pg_catalog.pg_class AS c"
            " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
            " WHERE n.nspname = 'app'"
        )
    ).scalar_one()
    if existing:
        raise RuntimeError(f"schema app must hold no relations before this revision ({existing})")


def _assert_postconditions(bind: Connection) -> None:
    tables = {
        row.relname: (row.owner, row.relrowsecurity, row.policies > 0)
        for row in bind.execute(
            text(
                "SELECT c.relname, pg_catalog.pg_get_userbyid(c.relowner) AS owner,"
                " c.relrowsecurity, (SELECT count(*) FROM pg_catalog.pg_policy AS p"
                "                    WHERE p.polrelid = c.oid) AS policies"
                " FROM pg_catalog.pg_class AS c"
                " JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace"
                " WHERE n.nspname = 'app' AND c.relkind IN ('r', 'p', 'v', 'm', 'f')"
            )
        )
    }
    if tables != dict.fromkeys(GRANTS, (OWNER, True, True)):
        raise RuntimeError(f"app tables, ownership or row-level security not as approved: {tables}")
    public = bind.execute(
        text(
            "SELECT count(*) FROM pg_catalog.pg_proc AS p"
            " JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace"
            " WHERE n.nspname = 'app' AND (p.proacl IS NULL OR EXISTS ("
            "   SELECT FROM pg_catalog.aclexplode(p.proacl) AS a WHERE a.grantee = 0))"
        )
    ).scalar_one()
    if public:
        raise RuntimeError(f"{public} app functions are executable by PUBLIC")
    missing = bind.execute(
        text(
            "SELECT count(*) FROM app_auth.accounts AS a"
            " WHERE NOT EXISTS (SELECT 1 FROM app.profiles AS p WHERE p.id = a.id)"
        )
    ).scalar_one()
    if missing:
        raise RuntimeError(f"{missing} accounts have no profile")
