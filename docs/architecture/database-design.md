# Database design

**Status:** Conceptual data model reflecting the approved [technical decisions](technical-decisions.md) (2026-12-06). Only the [authentication tables](#identity-and-authentication-tables) exist as migrations so far; for every other table, names are indicative. The [UX review gate](../design/user-flows.md#ux-review-gate) passed on 2026-12-07 (M2 sign-off), so the schema is no longer waiting on it; changes the five core flows required are applied here. The [open items](#open-items) still block the parts they name. The schema will be implemented as **Alembic revisions** in the backend, the single source of truth for database changes ([system architecture](system-architecture.md#database-migrations)); this replaced Supabase CLI SQL migrations on 2026-12-08.

**Platform (since 2026-12-08):** Neon PostgreSQL, accessed through SQLAlchemy 2.x by the restricted runtime role `pebble_backend`. Application tables live in the `app` schema (RLS enabled on every table); authentication tables in `app_auth`; the Alembic version table in `pebble_migrations` ([transition record, section 5](architecture-transition-2026-12-08.md#5-database-architecture)). Identity comes from Pebble's own authentication tables ([identity and authentication tables](#identity-and-authentication-tables)). *Superseded:* Supabase PostgreSQL with identity from Supabase Auth (`auth.users`). Only the platform changed; every table, constraint and rule below is unchanged unless marked.

## Core entities

| Table | Purpose | Key relationships |
|---|---|---|
| `app_auth.accounts`, sessions, single-use tokens, rate limits, email outbox, pending requests | Sign-in identity, sessions and authentication support (added 2026-12-08; created in T3; `app_auth` schema) | See [identity and authentication tables](#identity-and-authentication-tables) |
| `profiles` | User profile and preferences; kept as an anonymised tombstone after account deletion | `id` equals the account ID (previously the Supabase Auth user ID) |
| `spaces` | Personal or family financial context | Created by a profile; has members |
| `space_members` | Membership, role and membership status | Links profiles to spaces |
| `invitations` | Family-space invitations | Belongs to a family space; issued by its Owner |
| `wallets` | Manually managed money containers | Belongs to one space |
| `categories` | Income and expense classification; seeded per space | Belongs to one space |
| `transactions` | Income, expense, transfer and contribution records | Belongs to one space; references wallets and categories in the same space |
| `budgets` | One overall monthly spending limit (personal spaces in the MVP) | Belongs to one space |
| `budget_categories` | Category limits within budgets; **deferred** (Should-have), not created in the MVP | Links budgets and categories in the same space |
| `savings_goals` | Savings targets (personal spaces in the MVP) | Belongs to one space; has goal contributions |
| `goal_contributions` | Progress toward a goal; moves no money | Belongs to a goal in the same space |
| `audit_log` | Append-only record of changes | Space-scoped; not directly readable by members |
| `notifications` | User-visible alerts | Scoped to user and/or space |
| `recurring_payments` | Future recurring items | Post-MVP candidate |

## Space model

- **Space scoping:** a user has exactly one personal space and may belong to several family spaces. Every wallet, category, transaction, budget and goal belongs to exactly one space, and a record never becomes shared because its creator belongs to a family space.
- **Same-space references:** every table that references another space-scoped record also stores `space_id`, and references it through a **composite foreign key** `(…_id, space_id)`. A record can therefore never point at a wallet, category, goal or member in another space. The referenced tables declare `UNIQUE (id, space_id)` as the FK target.
- **Creation:** records are created directly in the selected space and are never moved between spaces.

## Tables (conceptual)

"Idempotency columns" below means `client_request_id` and `client_request_hash`, defined in [Idempotency by table](#idempotency-by-table).

### `profiles`
- `id` (equals `accounts.id`, previously `auth.users.id`; **no foreign key to the identity table**, so the tombstone can outlive the sign-in identity), `display_name`, `preferred_display_currency`, `status` (`active` | `deleted`), `deleted_at`, `version`, timestamps.
- **System-created:** the profile is created with the account in the registration transaction (approved 2026-12-08; added in M4, because T3 creates only the account; since T3 B3 that transaction runs in the background worker; previously a database trigger on Supabase sign-up); the personal space and its owner membership are created by the idempotent bootstrap call after the user selects the currency (approved 2026-12-07). Neither has idempotency columns ([idempotency by table](#idempotency-by-table)).
- **No `updated_by`, intentionally:** a profile is edited only by its own user (RLS `id = app.current_user_id()`; previously `auth.uid()`). The only other change is the system's anonymisation on account deletion. The editor is therefore always known, unlike space-scoped tables, which several members may edit. `version` still protects against concurrent edits from two of the user's devices.

### `spaces`
- `id`, `type` (`personal` | `family`), `name`, `primary_currency` (`CHAR(3)`, ISO 4217, validated by the backend), `created_by` → `profiles`, `updated_by`, `archived_at`, `archived_by`, `version`, timestamps, idempotency columns.
- **Creation:** a family space is created by a user request and carries a request ID. A personal space is system-created by the idempotent bootstrap operation after the user explicitly selects its currency (approved 2026-12-07); it is never created automatically at sign-up, and its idempotency columns are null.
- Partial unique index: one personal space per profile (`created_by` WHERE `type = 'personal'`).
- **Currency lock:** `primary_currency` cannot change once the space has its first financial record, as defined in [D2](technical-decisions.md#d2-family-roles-approved). `currency_locked_at` stores this permanently: once set it is never cleared, so archiving or deleting records does not unlock the currency. A trigger enforces it for every role, and `pebble_backend` cannot update the column.
- **Creating monetary objects (obligation for M5 and M6, approved 2026-12-30):** the permanent lock does not stop a user from submitting an amount in a currency they saw before the Owner changed it. Every creation of a monetary object therefore checks the currency the client last displayed, whether or not it is the space's first one and **also after `currency_locked_at` is set**.
  - **Applies to:** in M5, `wallets` (opening balance included) and every `transactions` record (income, expense, transfer, contribution and personally paid expense); in M6, `budgets`, `savings_goals` and `goal_contributions`.
  - **In one transaction, in this order:**
    1. The request carries `expected_primary_currency`, the currency the client last read from the space. It is required.
    2. Before inserting anything, lock the space row with `FOR NO KEY UPDATE`.
    3. After acquiring the lock, compare `expected_primary_currency` with the stored `primary_currency`.
    4. If they differ, return `409` (`currency-changed`) and insert or change nothing. The client refreshes and lets the user review the amount in the new currency; it never resubmits by itself.
    5. If they match, insert the record. Another change to the space, such as a new name, does not matter here, so this check replaces a comparison of the space `version`.
    6. If `currency_locked_at` is still null, set it in the same transaction. If the insert is rolled back, so is the lock.
  - **Why this lock:** a currency change takes the same `FOR NO KEY UPDATE` lock, so one waits for the other. A foreign key to the space is not enough: its `FOR KEY SHARE` lock does not conflict with a currency change. For the same reason, inserting members or invitations is not blocked. Creations in the same space, and changes to that space, wait for each other briefly. `FOR SHARE` would let creations run side by side, but the first one would then have to strengthen its lock, which can deadlock.
  - **Not with the caller's own rights:** Members may create wallets and transactions but may not update or lock the space row, so this needs a narrow `SECURITY DEFINER` function, owned by `pebble_owner`, that checks the caller's active membership.
  - **Tests:** for each kind of object: a mismatch creates nothing, before and after the currency is locked; the first object sets the lock and a rolled-back insert does not; both orders of the race with a currency change are safe.
- **Changes (M4):** the active Owner may change `name` and `primary_currency` of a personal or family space that is not archived. `Personal` is only the initial name of a personal space. The change is made with the current `version` (`PATCH /v1/spaces/{space_id}`). The audit entry lists the changed fields and the currency values, but not the name, which is free text.

### `space_members`
- PK `(space_id, profile_id)`; `role` (`owner` | `member`); `status` (`active` | `left` | `removed`); `joined_at`, `ended_at`, `ended_by`.
- Partial unique index: at most one active owner per space (`space_id` WHERE `role = 'owner' AND status = 'active'`).
- **Exactly one** owner is maintained by the ownership-transfer and lifecycle operations, which run in one transaction, plus a deferred constraint trigger checking that every non-deleted family space has one active owner.
- A personal space has exactly one membership, with role `owner` (trigger).
- Ended memberships are kept, so historical attribution (`created_by`, `paid_by_profile_id`) stays valid. Re-inviting a former member reactivates their row; the audit log keeps the history.
- **System-created:** rows come only from the personal-space bootstrap after currency selection (the Owner membership of the personal space), family-space creation (Owner) and invitation acceptance, never from a direct create request, so there are no idempotency columns. Role and status changes use row locks or conditional updates, not `version`.

### `invitations`
- `id`, `space_id` (family spaces only; trigger), `invited_email` (case-insensitive), `token_hash` (unique; the random token is shared as a link and never stored), `invited_by` → `profiles`, `status` (`pending` | `accepted` | `declined` | `revoked` | `expired`), `expires_at` (seven calendar days from creation, approved 2026-12-07), `responded_at`, `accepted_profile_id`, `created_at`, idempotency columns.
- Partial unique index: one pending invitation per `(space_id, invited_email)`.
- Not edited after creation; it changes only through status transitions (conditional updates), so it has no `version`. The Owner-only "reissue link" rotation replaces `token_hash`; the old link stops working immediately (approved 2026-12-07).
- Acceptance is a conditional update (`WHERE status = 'pending' AND expires_at > now()`), so an invitation cannot be accepted twice. Who may view, accept or decline is defined by the invitation-token exception in [Access control](#access-control). Revocation sets `status = 'revoked'`. No email is sent by Pebble ([D12](technical-decisions.md#d12-invitation-delivery-approved)).

### `wallets`
- `id`, `space_id`, `name`, `opening_balance` (`NUMERIC(19,4)`, may be negative or zero), `opening_date`, `created_by`, `updated_by`, `archived_at`, `archived_by`, `version`, timestamps, idempotency columns. `UNIQUE (id, space_id)`.
- **Implemented in M5 slice 1** (revision `a9d4c3f17b62`; creation and editing, not archiving). The idempotency columns are `NOT NULL`: every wallet is created by a request.
- **Creation** passes the currency gate `app.lock_space_currency(space_id, expected_currency)` first, as described under [`spaces`](#spaces). The function checks active membership before and after taking the lock, returns the stored currency, sets `currency_locked_at` only on a match, and never changes the space `version`.
- **A wallet implies a locked currency:** the trigger `wallets_write_check` refuses, for every role, a wallet in a space that is archived or whose currency is not locked. A creation path that skips the gate fails.
- **Permissions:** RLS lets active members read and insert in their own name; the Owner updates any wallet and a Member the ones they created. The same trigger refuses a change of `opening_balance` or `opening_date` by anyone but the Owner.
- **`opening_date`:** sent by the client as the user's own date and stored as entered; the server applies no clock or time zone to it. Whether a future date is refused is not decided. Its effect on history is still an [open item](#open-items).
- **Names** need not be unique within a space.
- **Precision:** the backend refuses (`422`) an `opening_balance` with more decimal places than the space's currency has (`backend/app/currencies.py`; never rounded). The column stays `NUMERIC(19,4)` for every currency.

### `categories`
- `id`, `space_id`, `kind` (`income` | `expense`), `name`, `archived_at`, `created_by`, `updated_by`, `version`, timestamps, idempotency columns. `UNIQUE (id, space_id)`.
- **Creation:** seeded per space at creation ([proposed default list](technical-decisions.md#proposed-default-category-list)); seeded rows are system-created, with null idempotency columns and `created_by` set to the space creator. Categories added later by the user carry a request ID.
- Categories referenced by transactions are archived, not deleted (`ON DELETE RESTRICT`).

### `transactions`

| Column | Notes |
|---|---|
| `id`, `space_id` | |
| `type` | `income` \| `expense` \| `transfer` \| `contribution` |
| `contribution_direction` | `in` \| `out`; required only for contributions |
| `amount` | `NUMERIC(19,4)`, `CHECK (amount > 0)`; direction comes from `type` and `contribution_direction` |
| `occurred_on` | `DATE` as entered by the user (avoids time-zone shifts at period boundaries) |
| `funding_source` | `wallet` \| `member_personal` (default `wallet`) |
| `wallet_id` | Income and expense wallet, transfer source, or contribution wallet. FK `(wallet_id, space_id)` → `wallets(id, space_id)` |
| `destination_wallet_id` | Transfers only. FK `(destination_wallet_id, space_id)` → `wallets(id, space_id)` |
| `category_id` | Income and expense only. FK `(category_id, space_id)` → `categories(id, space_id)` |
| `paid_by_profile_id` | Personally paid expenses only. FK `(space_id, paid_by_profile_id)` → `space_members(space_id, profile_id)` |
| `note` | Optional |
| `created_by`, `updated_by` | → `profiles`; set by the backend from the authenticated user, never from client input |
| `created_at`, `updated_at`, `version` | `version` is used for optimistic concurrency |
| `deleted_at`, `deleted_by` | Soft delete |
| `client_request_id`, `client_request_hash` | Idempotency columns ([idempotency by table](#idempotency-by-table)) |

Composite FKs use the default `MATCH SIMPLE`, so a null `wallet_id`, `destination_wallet_id`, `category_id` or `paid_by_profile_id` is valid where the `CHECK` constraints below allow it.

**`CHECK` constraints:**
1. `amount > 0`
2. `(type = 'transfer') = (destination_wallet_id IS NOT NULL)`
3. `(type = 'contribution') = (contribution_direction IS NOT NULL)`
4. `(type IN ('income', 'expense')) = (category_id IS NOT NULL)`
5. `funding_source = 'member_personal'` ⇒ `type = 'expense' AND wallet_id IS NULL AND paid_by_profile_id IS NOT NULL`
6. `funding_source = 'wallet'` ⇒ `wallet_id IS NOT NULL AND paid_by_profile_id IS NULL`
7. `destination_wallet_id IS NULL OR destination_wallet_id <> wallet_id` (source and destination differ; written this way so personally paid expenses, where both are null, pass)

**Trigger or backend checks** (these need other tables, so a `CHECK` constraint cannot express them):
- The category's `kind` matches `type`.
- `member_personal` is used only in family spaces.
- The payer is an **active** member when the record is created or edited.
- Referenced wallets are not archived, and the space is not archived, when the record is created or edited.

### `budgets`
- **One overall monthly budget per personal space** ([D15](technical-decisions.md#d15-budgets-in-the-mvp-approved)): `id`, `space_id`, `monthly_limit` (`NUMERIC(19,4)`, greater than 0), `created_by`, `updated_by`, `version`, timestamps, idempotency columns.
- Spent for a month = expenses in the space dated in that calendar month (soft-deleted rows excluded).
- Natural key: `UNIQUE (space_id)` if the limit is one standing amount, or `UNIQUE (space_id, month)` if it is set month by month. Which model applies is decided in M6.
- Restricted to personal spaces in the MVP by trigger and RLS; the table stays space-aware for deferred shared budgets.
- `budget_categories` (category limits) is deferred and not created in the MVP.

### `savings_goals`
- Fields from the approved requirements ([PRD section 5, Savings goals](../product/product-requirements.md#5-functional-requirements); [journey 4](../product/user-journeys.md#4-create-a-savings-goal)):

| Column | Notes |
|---|---|
| `id`, `space_id` | `UNIQUE (id, space_id)`, the target of the `goal_contributions` composite FK |
| `name` | Required |
| `target_amount` | `NUMERIC(19,4)`, `CHECK (target_amount > 0)`, in the space's primary currency |
| `target_date` | Optional `DATE` |
| `completed_at` | Set when the user marks the goal completed (journey 4, step 6) |
| `created_by`, `updated_by` | → `profiles`; set by the backend from the authenticated user |
| `created_at`, `updated_at`, `version` | `version` is used for optimistic concurrency on edits |
| `client_request_id`, `client_request_hash` | Idempotency columns |

- **Progress is derived, not stored:** the sum of the goal's non-deleted `goal_contributions`, compared with `target_amount`. Remaining amount = target − progress.
- Restricted to personal spaces in the MVP by trigger and RLS; the table stays space-aware for deferred shared goals.
- No wallet reference: a goal does not hold money.
- Archiving or deleting goals, and how supported adjustments are represented, are not yet specified; both are decided in M6.

### `goal_contributions`
- `id`, `space_id`, `goal_id` (FK `(goal_id, space_id)` → `savings_goals(id, space_id)`), `amount` (`NUMERIC(19,4)`, greater than 0), `occurred_on`, `note`, `created_by`, `updated_by`, `version`, timestamps, `deleted_at`, `deleted_by`, idempotency columns.
- **No wallet reference:** goal contributions do not move money or change wallet balances, and are not income or expenses.
- How "supported adjustments" (PRD) are represented is decided in M6; the `amount > 0` rule may be revisited then.

### `audit_log`
- `id` (generated by the application), `space_id`, `entity_type`, `entity_id`, `action` (e.g. create, update, delete, archive, restore, membership change, ownership transfer, expiry), `actor_type` (`user` | `system`), `actor_profile_id` (nullable; set only when `actor_type = 'user'`), `occurred_at`, `changed_fields`, `before`, `after` (stored as IDs and values, **never names or contact details**), `request_metadata`.
- Append-only: the runtime role has `INSERT` only, with no unrestricted `SELECT`. IDs are generated by the application, so inserts need neither `SELECT` nor `RETURNING`. It is written in the same transaction as the change it records.
- For a user-requested change, `actor_type = 'user'` and `actor_profile_id` is the authenticated user who requested it. A change with no user caller (invitation expiry) uses `actor_type = 'system'` with a null `actor_profile_id` (approved 2026-12-07); it never carries a borrowed or invented profile ID.
- An idempotent replay writes no audit entry: the audit insert happens in the same savepoint as the record insert, or after the replay decision, so a replay never leaves an orphan audit row.
- No member access through RLS. The API reads activity history only through a narrowly scoped `SECURITY DEFINER` function that checks active membership and returns an explicit field allowlist ([D8](technical-decisions.md#d8-change-history-approved)). Its implementation belongs to the M4 identity and space foundation.

## Wallet balances

- **Derived balances are authoritative** ([D5](technical-decisions.md#d5-balances-approved)). A `wallet_balances` view or function computes them, and it excludes soft-deleted rows. **Implemented (M5 slice 1)** as the function `app.wallet_balances(space_id)`, `SECURITY INVOKER`, so row-level security on `wallets` applies. Until transactions exist it returns the opening balance; each later revision that adds a kind of record extends this one function. No column stores a balance.
- A wallet's balance is:
  - its `opening_balance`
  - plus income with `wallet_id` = the wallet
  - plus contributions `in` to the wallet
  - plus transfers with `destination_wallet_id` = the wallet
  - minus expenses with `wallet_id` = the wallet
  - minus contributions `out` of the wallet
  - minus transfers with `wallet_id` = the wallet (the source)
- Personally paid expenses (`wallet_id IS NULL`) and goal contributions never affect balances.
- A historical balance is the same calculation limited to `occurred_on <= date`.
- **Opening date (not yet specified):** no approved rule yet defines how `opening_date` interacts with history. Two questions are open: whether records may be dated before a wallet's `opening_date`, and what balance is reported for a date before it. The calculation above is therefore defined only for dates on or after `opening_date`. This is an [open item](#open-items) blocking historical-balance implementation.
- Negative balances are allowed. The API returns a warning, not an error.

## Integrity, concurrency and idempotency

- **Single-row records:** every financial event (including a transfer) is one row, so there are no multi-row writes that could be partially applied.
- **One transaction per write:** each user-requested write and its `audit_log` entry, attributed to the requesting user, commit in one database transaction.
- **System-initiated writes** (invitation expiry, whose stored status is set inside write transactions): recorded in `audit_log` with `actor_type = 'system'` and a null actor, in the same transaction (approved 2026-12-07). They are never attributed to a user who did not request them.
- **Idempotent creation:** see [Idempotency by table](#idempotency-by-table) and the API-level [idempotency contract](system-architecture.md#idempotency-contract).
- **Optimistic concurrency:** every table whose fields users edit (`profiles`, `spaces`, `wallets`, `categories`, `transactions`, `budgets`, `savings_goals`, `goal_contributions`) has `version`; updates require the current `version`, and a stale version is rejected (HTTP 409).
- **State transitions instead of edits:** `space_members` (ownership transfer, leaving, removal) and `invitations` (accept, decline, revoke, reissue link, expiry) change only through row locks or conditional updates inside one transaction, so they have no `version`. Space archiving and unarchiving are also state transitions. Rules: [State transitions](#state-transitions).
- **Append-only:** `audit_log` is never updated.

## Idempotency by table

**Columns** (on the eight tables below, whose rows users create by request):
- `client_request_id` `UUID`, nullable. It is null only for rows the system creates itself (the personal space created by the bootstrap operation, seeded categories). `profiles` and `space_members` are always system-created and have no idempotency columns.
- `client_request_hash` `BYTEA`, nullable together with `client_request_id`: SHA-256 of the canonical JSON of the normalised request payload ([contract](system-architecture.md#idempotency-contract)).
- `CHECK ((client_request_id IS NULL) = (client_request_hash IS NULL))`.
- **Uniqueness:** `UNIQUE (<actor column>, client_request_id)` on each table. Scope = one authenticated user and one resource type (one table). PostgreSQL treats null keys as distinct, so system-created rows never conflict.
- The actor column is always set by the backend from the verified session's account ID (previously the verified JWT `sub`), never from client input.

| Create operation | Table | Actor column | Uniqueness | Additional natural key | Replay response |
|---|---|---|---|---|---|
| Create family space | `spaces` | `created_by` | `UNIQUE (created_by, client_request_id)` | none | `200`, the space |
| Create invitation | `invitations` | `invited_by` | `UNIQUE (invited_by, client_request_id)` | one pending invitation per `(space_id, invited_email)`; a new key for the same pending email returns `409` (problem type `invitation-pending`) | `200`, the invitation **without a link** (see note) |
| Create wallet | `wallets` | `created_by` | `UNIQUE (created_by, client_request_id)` | none | `200`, the wallet |
| Create category | `categories` | `created_by` | `UNIQUE (created_by, client_request_id)` | none | `200`, the category |
| Create transaction (all types) | `transactions` | `created_by` | `UNIQUE (created_by, client_request_id)` | none | `200`, the transaction |
| Create monthly budget | `budgets` | `created_by` | `UNIQUE (created_by, client_request_id)` | `space_id` (or `space_id`, month; M6); a new key when a budget already exists returns `409` (problem type `already-exists`) | `200`, the budget |
| Create savings goal | `savings_goals` | `created_by` | `UNIQUE (created_by, client_request_id)` | none | `200`, the goal |
| Record goal contribution | `goal_contributions` | `created_by` | `UNIQUE (created_by, client_request_id)` | none | `200`, the contribution |

**Invitation replay note (approved 2026-12-07):** only the token's hash is stored, so a replay cannot return the original link. The replay returns the invitation without a link, and the Owner obtains a working link through the Owner-only "reissue link" operation that replaces `token_hash` (any earlier link stops working immediately). This affects only the rare case where the first response was lost.

**Operations made idempotent by other mechanisms** (no request ID):

| Operation | Mechanism | Repeat response |
|---|---|---|
| Registration: account and profile | One transaction creates both (the profile from M4; T3 creates a pending account without a credential, which is created through the emailed link); `profiles.id` = account ID (previously the auth user ID) | Not repeatable as a create: an existing email receives the generic registration response ([transition record, section 6.6](architecture-transition-2026-12-08.md#66-enumeration-resistance)) |
| Personal-space bootstrap (after the user selects the currency): personal space and owner membership | Natural keys: one personal space per profile; membership PK. Inserts use `ON CONFLICT DO NOTHING` | Existing rows; nothing new written |
| Category seeding | Runs inside the space-creation transaction, so it happens once per space | Not separately callable |
| Updates (all editable tables) | Optimistic concurrency on `version` | Stale version: `409` |
| Soft deletes (transactions, goal contributions) and wallet archiving | Conditional update `WHERE deleted_at IS NULL` or `WHERE archived_at IS NULL` | Already deleted or archived: `204`; nothing written |
| Membership and invitation state transitions | Row locks or conditional updates | See [State transitions](#state-transitions) |

## State transitions

These operations change the state of an existing membership, invitation or space. They do not use `client_request_id`; each one is made repeat-safe by its own transactional or conditional-update mechanism.

**Rules common to all of them:**
- **Authorisation:** as defined once in [Access control](#access-control). Accept and decline use the invitation-token exception; every other operation here uses the space-membership rule, with permissions from [PRD section 13](../product/product-requirements.md#13-account-and-space-lifecycle). Two narrow, row-level cases are stated in their rows: the ownership-transfer no-change repeat, and leaving after the membership has already ended.
- **Audit:** each user-requested transition, on first success, writes its state change and one `audit_log` entry attributed to the requesting user (`actor_type = 'user'`, `actor_profile_id`), in the same database transaction. Invitation expiry is not user-requested; when a write transaction stores it, the same transaction writes an `audit_log` entry with `actor_type = 'system'` and no actor (approved 2026-12-07).
- **Repeat after success:** returns the same success response as the original request, writes nothing and adds no audit entry.
- **Conflicting state:** returns `409` with a problem type that names the current state (for example `invitation-expired`, `owner-cannot-leave`).

| Operation | Who may perform it | Mechanism | Success response | Repeat after success | Conflicting current state |
|---|---|---|---|---|---|
| Accept invitation | The signed-in invitee, with a verified email matching `invited_email` | Conditional update `WHERE status = 'pending' AND expires_at > now()` to `accepted`, and in the same transaction an insert or reactivation of the `space_members` row as an active Member | `200` with the membership | Already accepted by the same profile: `200` with the membership | Accepted by another profile, declined, revoked or expired: `409`. Already an active member of the space: `409` (`already-member`). Token, session or email checks fail: as in [Access control](#access-control) |
| Decline invitation | The signed-in invitee, as above | Conditional update `WHERE status = 'pending' AND expires_at > now()` to `declined` | `200` with the invitation | Already declined by the same invitee: `200` | Accepted, revoked or expired: `409` |
| Revoke invitation | The active Owner | Conditional update `WHERE status = 'pending'` to `revoked` | `204` | Already revoked: `204` | Accepted, declined or expired: `409` |
| Invitation expiry | The system (no caller) | **Reads never write.** A read treats a `pending` invitation whose `expires_at <= now()` as expired in its response, without changing the row. Write operations already guard on `expires_at > now()` (accept, decline), so an expired invitation cannot be acted on whatever its stored status. A new invitation to the same email must not be blocked by an expired one. **Approved 2026-12-07:** the expiry period is seven calendar days from creation; the stored `status` becomes `expired` inside the write transactions that touch the invitation, which expire stale pending invitations (for example before allowing a replacement invitation to the same email); reads stay side-effect-free. **Audit:** expiry is never attributed to the Owner, the invitee or any user whose request encounters it; it is recorded with `actor_type = 'system'` and no profile ID | Not a request | Not applicable | Accepting or declining an expired invitation: `409` (`invitation-expired`) |
| Transfer ownership | The active Owner. **Narrow exception:** any active member receives the no-change repeat response described here; it changes nothing and reveals only roles that every member can already see | One transaction: lock the space's active `space_members` rows (`FOR UPDATE`); check that the caller is the active Owner and the target is an active Member; set the caller's role to `member` and the target's to `owner`. The deferred trigger confirms exactly one active Owner at commit | `200` with the current Owner and members' roles | **The requested new Owner is already the active Owner** (for example, an earlier request succeeded): `200` with the current roles and no change. Any active member may receive this response, because roles are visible to all members | Every other request from someone who is not the active Owner: `403` from an active Member, `404` from a non-member. Target is not an active member (left, removed or never joined): `409` (`not-active-member`). Concurrent transfers are serialised by the row locks; the later one then sees the new state |
| Remove a member | The active Owner | Conditional update `WHERE space_id = … AND profile_id = … AND status = 'active' AND role = 'member'` to `removed`, setting `ended_at` and `ended_by` | `204` | Membership already `removed`: `204`. Already ended by the member leaving: `204`, with status kept as `left` | Target is the Owner, including the caller: `409` (`owner-cannot-be-removed`). No membership row for that profile in the space: `404` |
| Leave a family space | An active Member, for their own membership only | Conditional update `WHERE profile_id = caller AND status = 'active' AND role = 'member'` to `left`, setting `ended_at` | `204` | Caller's membership already `left` or `removed`: `204`. The non-member `404` rule is not applied here, because the caller holds an ended membership in this space | Caller is the Owner: `409` (`owner-cannot-leave`); the Owner must transfer ownership first, or archive or delete the space if no other members remain. Personal spaces cannot be left |
| Archive a family space | The active Owner | One transaction: conditional update `spaces SET archived_at, archived_by WHERE type = 'family' AND archived_at IS NULL`; pending invitations set to `revoked` | `200` with the space | Already archived: `200` with the space, unchanged | Personal space: `409` (`personal-space`) |
| Unarchive a family space | The active Owner | Conditional update `WHERE type = 'family' AND archived_at IS NOT NULL` clearing `archived_at` | `200` with the space | Already active: `200` with the space, unchanged | None. Invitations revoked at archiving stay revoked; the Owner creates new ones |

**Not yet specified:** whether ownership transfer and member removal are allowed while a space is archived. PRD section 13 makes an archived space read-only but explicitly allows members to view it and leave. This is listed in the [open items](#open-items).

## Access control

Backend authorisation enforces the rules below. RLS mirrors them as defence in depth; see the [system architecture](system-architecture.md#security-model).

- **Space-membership rule:** every read or write of a space or its records requires an **active** membership in that space, and the role the [D2 role matrix](technical-decisions.md#d2-family-roles-approved) requires. Non-members receive `404`, so the space's existence is not revealed; active members without the required role receive `403`. Ended memberships lose access immediately.
- **Invitation-token exception:** this is the only exception. Viewing, accepting or declining an invitation (`/v1/invitations/{token}`) is authorised by the invitation token from the link, an authenticated session, and a **verified** email that matches `invited_email`:
  - Unknown token: `404`. Email mismatch or unverified email: `403`. Neither response reveals the space name, the inviter or any other space information ([F4](../design/user-flows.md#f4-family-invitations)).
  - With a match, the invitee sees only the invitation (space name, inviter's display name, status, expiry) and may only accept or decline it.
  - The token grants no access to the space's records, members or other endpoints. Access begins only when acceptance creates an active membership.
- **Personal spaces:** accessible only to their owner. No family role grants access to personal-space records.
- **RLS mode:** `ENABLE ROW LEVEL SECURITY` on every `app` table, without `FORCE` by default ([transition record, section 5.6](architecture-transition-2026-12-08.md#56-row-level-security-and-function-security)).
- **Membership helpers:** RLS policies use narrow `SECURITY DEFINER` helper functions (e.g. `is_active_member(space_id)`, `member_role(space_id)`) owned by `pebble_owner`, with an empty fixed `search_path`, fully qualified references, no dynamic SQL, restricted arguments and results, no `PUBLIC` execute and explicit `EXECUTE` for `pebble_backend`. The caller's identity comes from `app.current_user_id()` (`SECURITY INVOKER`), which reads the transaction-local `pebble.user_id` setting ([transition record, section 5.5](architecture-transition-2026-12-08.md#55-request-identity-and-appcurrent_user_id)).
- **Audit log:** `audit_log` is not readable by members.

## Identity and authentication tables

**Added 2026-12-08; schema `app_auth` approved (no RLS; explicit restricted grants; backend-only). The first six tables were created on 2026-12-09 by Alembic revision `9dc99c11277d` (T3 B1); `auth_requests` by `3d86e34029a5` (T3 B3, awaiting review; applied to the local database on 2026-12-10), and changed by `7c1f0b9a52de` (2026-12-27; applied only to ephemeral CI databases, not to the local database)** with the T3 decisions ([transition record, sections 6 and 10](architecture-transition-2026-12-08.md#6-authentication-architecture)). The revisions are the source of truth for columns and constraints; this table summarises them.

| Table | Purpose | Key rules |
|---|---|---|
| `accounts` | Sign-in identity | `id` (the profile shares it); `email` `citext` with a plain `UNIQUE` constraint (accounts are hard-deleted), stored as submitted after NFC normalisation and compared with an explicit `citext` cast; `email_verified_at`; `status` (`active` \| `disabled`); timestamps. Deleted on account deletion, leaving the profile tombstone |
| `password_credentials` | The password, apart from the account row (T3). An account has none until its password is created through the emailed link | `account_id` (primary key); `password_hash` (Argon2id only, parameters encoded); `version`, increased on every password change and re-checked before a session is created; `changed_at` |
| `sessions` | Server-side sessions for Web (cookie) and Android (bearer) | `token_hash` (SHA-256 of the opaque token, 32 bytes, unique; the token itself is never stored); `account_id`; `client_type` (`web` \| `android`, set by the sign-in route); created, last seen, idle and absolute expiry, `revoked_at` and `revoked_reason`. All of an account's sessions are revoked on password reset and deleted on account deletion |
| `account_tokens` | Email verification and password reset | `token_hash` unique; `purpose`; `account_id`; `seed` (random; the emailed token is re-derived from it with a backend key, so the database holds no usable token); `expires_at`; `consumed_at`; `superseded_at`. Consumed once with a conditional update `WHERE consumed_at IS NULL AND superseded_at IS NULL AND expires_at > now()`; issuing a new token supersedes the live one, and a partial unique index allows one live token per account and purpose |
| `rate_limits` | Database-backed rate limiting | Keyed by action, subject kind, a keyed hash (HMAC) of the subject (email, email and IP, client IP or account), never raw values, window length and window start; counters incremented by atomic upsert; expired rows purged |
| `email_outbox` | Verification, reset and notice emails, queued in the transaction that caused them (the worker's for registration, resend and reset requests) and sent by the background worker | `account_id`; `template`; `token_id` for link-bearing emails; status, attempts, next attempt, lease and a controlled error class. No recipient, body or token is stored: they are resolved and derived at send time. Deleted for the account on account deletion |
| `auth_requests` | Accepted registration, verification resend and password reset requests waiting for the background worker (T3 B3) | `kind`; `email` (canonical address); never a password or hash (`7c1f0b9a52de` removed that column); attempts, next attempt and a controlled error class; `expires_at` (24 hours after acceptance). Pending rows only: deleted when processed or given up, and by maintenance once expired. No foreign key, because the account may not exist. The runtime role cannot update the stored address |

- All tables above live in `app_auth`. They are not member-visible and are never exposed through the activity history.
- **Deletion compatibility (T3 correction D):** every foreign key on these tables points to `app_auth.accounts` (or `account_tokens`) with `ON DELETE CASCADE`, and nothing outside `app_auth` references them (test-enforced). Deleting an account row therefore removes only its authentication data; `profiles` (no foreign key to `accounts`), the tombstone and the audit history are untouched. Account deletion itself is implemented with M4, not T3.
- **Pending requests and deletion:** `auth_requests` has no foreign key and is keyed by address, so deleting an account does not delete its pending requests ([transition record, section 6.8](architecture-transition-2026-12-08.md#68-account-deletion)). Their 24-hour lifetime is a policy: a request past `expires_at` is never processed, but its row stays until the maintenance pass deletes it, so removal depends on maintenance running.
- Invitation tokens stay in `invitations` ([invitations](#invitations)) and are not merged with these tokens.
- An account whose email is not verified cannot accept an invitation, as before.

### Planned changes for H2 (approved design, not implemented)

**Approved by the product owner on 2026-12-27. No migration exists, and none of these tables or columns exists in any database.** Rules, limits and reasons: [transition record, section 6.10](architecture-transition-2026-12-08.md#610-sign-in-throttling-and-account-recovery-h2). Names and types may still change in review; the migration will be the source of truth.

**New tables (`app_auth`):**

| Table | Purpose | Key rules |
|---|---|---|
| `attempt_counters` | Rolling-window counters for sign-in failures, wrong current passwords and successful password changes | One row per action, subject kind, subject hash and key number (primary key). Subject kinds: account (unknown clients), account (remembered devices combined), email and IP, device, account (password change), account (successful changes). `entries` holds database timestamps, at most as many as the limit. Checked, trimmed and extended by one atomic statement; `expires_at` for purging |
| `remembered_devices` | Remembered-device allowances. **Not an authenticator** | `id`; `account_id`; `token_hash` (SHA-256, 32 bytes, unique; the token is never stored); `client_type`; `lineage_id`, which keeps the failure history across rotation; `issue_number`, increasing for each account; created, `expires_at` (90 days, never extended), `revoked_at` and reason. At most five live rows per account, enforced under the account lock |
| `mailbox_quotas` | Email quotas for each mailbox | Primary key: mailbox hash and key number. The hash is an HMAC of the address after the provider-specific alias rule; the normalised address itself is never stored. `normaliser_version`; for each category (recovery, recovery reserve, canonical registration, alias registration, account exists, digest), the times of queued emails and of possibly accepted handoffs; `expires_at`. Not linked to an account, so account deletion does not reset it |
| `account_mailboxes` | Finds the accounts of one mailbox without changing `accounts` | Primary key: `account_id` and key number; mailbox hash; `normaliser_version`. Two rows per account while a key or rule is being changed. Accounts are never merged through it |
| `recovery_turns` | Recovery requests that wait for their turn | `account_id` (primary key, so at most one per account); `requested_at`, set by the request that opened the turn; `last_served_at`; `waiting`. No expiry while waiting. Holds no address, token or link |
| `security_notices` | One row per signed-in password change or completed reset that has to be reported | `id`; `account_id`; `kind` (`password_changed` \| `reset_completed`); `occurred_at`; the outbox email whose handoff last included it (`ON DELETE SET NULL`); `reported_at`, set only when the provider accepts that handoff; `closed_at`, set only when an operator closes the event as undelivered; `suppressed_at`, set when a handoff that lists the event starts, cleared only if the digest will be retried and the provider cannot have accepted any handoff of it, and kept if that email is deleted. An event with `suppressed_at` joins a new digest but never starts one. A requeue clears `closed_at` and `suppressed_at`. A row is never both reported and closed. Written in the transaction that saves the password. A row that is neither reported nor closed is never purged by maintenance. The number of rows is not limited |
| `operator_alerts` | Durable alerts about security digests that could not be delivered. Written in Stage 2; delivered to an operator only from Stage 6 | `id`; `cause` (72 hours without success, permanent failure, last ambiguous attempt); the digest email concerned (`ON DELETE SET NULL`); `raised_at`; `notified_at`, set only when notification is confirmed; `resolution` (`requeued` \| `closed_undelivered`) and `resolved_at`, set only by an operator. At most one per digest and cause, written in the same transaction as the state it reports. Holds no address, token or link. Never purged before it has been notified, or while its digest is kept |

**Changed tables:**

| Table | Change |
|---|---|
| `email_outbox` | New final status `uncertain` for an ambiguous outcome. The design's other states map to the existing values: Queued `pending`, Sending `sending`, Accepted `sent`, Failed `dead`. New `handoff_started_at` marker and a count of possibly accepted handoffs. New mailbox hash and key number, so that waiting emails (`pending` or `sending`, not expired) can be limited to exactly eight for each mailbox: three recovery, one canonical registration, two alias registration, one account-exists and one digest. This limit does not apply to `security_notices` or `recovery_turns`. Partial unique indexes allow one waiting email per account and category, and one waiting digest per mailbox and key number; the mailbox lock covers the time when two keys are in use. A digest row must not have a `token_id`. Its events are read from `security_notices` when its handoff starts, and masked identifiers are computed then, never stored |
| `account_tokens` | No new column. A request no longer supersedes a live token; the emails sent for a link are counted from its outbox rows, which must be kept at least as long as the link can be used |
| `password_credentials` | No new column. `changed_at` is taken from the database clock after the counter lock is held, so that it can be compared with reservation times |
| `auth_requests` | Stage 4: a marker that the request came from a remembered device. The server sets it when it stores the request, after checking the device token; it is never copied from a client value, and the runtime cannot update it |
| `rate_limits` | Kept for the fixed-hour IP limits and the submissions of each link, with a key number and the new actions and subject kinds in its checks. The subject of a link's limit is a keyed hash, never the token. A slot is reserved by one atomic statement. After a `503`, once it is confirmed that nothing was processed, the submission's own slot is given back in the window it was reserved in. The email, email-and-IP and account windows move to the new tables |

**Constraints and privileges:**

- Every foreign key points to `app_auth` rows with `ON DELETE CASCADE`, as for the existing tables, **except the references from `security_notices` and `operator_alerts` to `email_outbox`, which use `ON DELETE SET NULL`**: deleting an email never deletes an event or an alert.
- **Account deletion** is separate from outbox cleanup. Deleting an account removes its devices, notices, mailbox link and recovery turn; hashed counters and quotas expire on their own. If the deleted account's address was the recipient of a waiting digest, the other accounts' events stay unreported. Those never handed off still get their first digest; the rest wait for a new event or a requeue.
- Lock order: mailbox quota rows (both key numbers, in ascending order), then the account row, then its recovery turn, then attempt counters. The mailbox comes first because the quota is checked before an account is created. Saving a password locks the account and stores an event without the mailbox lock; the worker creates the digest. Reserving an attempt locks only counter rows. No connection is held while hashing.
- `pebble_backend` gets only the privileges each statement needs, by column where it updates. It cannot change a device's account or token hash, or a notice's account, kind or time, or an account's mailbox hash; mailbox rows are only inserted and deleted.
- Maintenance purges counters, quotas and devices after they expire, and notices seven days after they are reported or closed. Finished emails, `uncertain` ones included, are purged after seven days, but an `uncertain` or permanently failed (`dead`) digest is kept while any event it contained is neither reported nor closed, and then for seven days after the last of them is. An event refers only to its latest email, so maintenance checks every event of the mailbox stored before that digest's handoff started.

**Migration:** forward-only Alembic revisions after `7c1f0b9a52de`, written with their stage and tested from empty, stepwise and on a database with live links and queued emails. Counters start empty; this is acceptable only because no hosted database exists. If one exists by then, the change needs a transition that does not reset limits.

## Indexes (initial)

- `transactions (space_id, occurred_on DESC, id) WHERE deleted_at IS NULL`: lists, family overview, period totals.
- `transactions (wallet_id)` and `transactions (destination_wallet_id)`: balances.
- `transactions (space_id, category_id, occurred_on)`: category breakdowns.
- `goal_contributions (goal_id) WHERE deleted_at IS NULL`: goal progress.
- `space_members (profile_id) WHERE status = 'active'`: "my spaces" and RLS lookups.
- `invitations (token_hash)` unique.
- `audit_log (space_id, occurred_at DESC)`: activity history.
- The idempotency unique constraints above also serve as replay lookups.

## Lifecycle and deletion

Product rules: [PRD section 13](../product/product-requirements.md#13-account-and-space-lifecycle).

| Event | Data effect |
|---|---|
| Transaction deleted | Soft delete (`deleted_at`, `deleted_by`). Excluded from balances and analytics. Recorded in `audit_log`. There are no separate reversal records in the MVP; corrections are edits recorded in the audit log. |
| Goal contribution deleted | Soft delete (`deleted_at`, `deleted_by`); excluded from goal progress. |
| Wallet archived | `archived_at` set; history and balance kept; no new or edited records reference it. |
| Member leaves or is removed | `space_members.status` → `left` or `removed`; RLS access ends; records and attribution are kept. |
| Ownership transfer | In one transaction: the previous owner's role → `member`, the new owner's role → `owner`; audited. |
| Family space archived | `archived_at` set; writes rejected; pending invitations → `revoked`. |
| Family space permanently deleted | Allowed only when the space is archived and the Owner is its only active member. The space and its space-scoped rows are deleted. Retention of its audit entries is flagged for legal review. |
| Account deleted | The personal space and its rows are deleted, along with family spaces where the user is the only active member. Other memberships → `left`. Profile → tombstone (`status = 'deleted'`, name and contact details removed). Matching `invitations.invited_email` values are removed. The sign-in identity (`app_auth.accounts` row), all sessions, all outstanding verification and reset tokens and the account's queued emails are deleted (previously: the Supabase Auth user is deleted). Shared records and audit entries keep the tombstone ID and show "Former member (account deleted)". |

Statutory retention periods, backup persistence and erasure obligations are **not defined here** and are flagged for legal and privacy-policy review.

## Relationship sketch

```mermaid
erDiagram
  PROFILES ||--o{ SPACE_MEMBERS : joins
  SPACES ||--o{ SPACE_MEMBERS : contains
  SPACES ||--o{ INVITATIONS : issues
  SPACES ||--o{ WALLETS : owns
  SPACES ||--o{ CATEGORIES : defines
  SPACES ||--o{ TRANSACTIONS : contains
  SPACES ||--o{ BUDGETS : contains
  SPACES ||--o{ SAVINGS_GOALS : contains
  SPACES ||--o{ AUDIT_LOG : records
  WALLETS ||--o{ TRANSACTIONS : "source or wallet"
  WALLETS ||--o{ TRANSACTIONS : "transfer destination"
  CATEGORIES ||--o{ TRANSACTIONS : classifies
  SPACE_MEMBERS ||--o{ TRANSACTIONS : "paid by (personal funds)"
  PROFILES ||--o{ TRANSACTIONS : creates
  PROFILES ||--o{ SAVINGS_GOALS : creates
  SAVINGS_GOALS ||--o{ GOAL_CONTRIBUTIONS : receives
```

## Open items

| Item | Blocks |
|---|---|
| Approve the [default category list](technical-decisions.md#proposed-default-category-list) | Category seeding (M5, step 6) |
| ~~[UX review gate](../design/user-flows.md#ux-review-gate) outcome~~ **Resolved:** passed 2026-12-07 ([changelog](../planning/changelog.md)) | No longer blocks locking the schema or the M4 foundation |
| ~~Invitation replay: confirm the "reissue link" mechanism ([idempotency by table](#idempotency-by-table))~~ **Resolved (2026-12-07):** a minimal Owner-only token rotation ("reissue link") is included; the old token stops working immediately and only token hashes are stored ([changelog](../planning/changelog.md#2026-12-07--m4-decisions-approved-and-stage-a2-local-supabase)) | No longer blocks Invitation endpoints (M4 foundation) |
| ~~Invitation expiry period~~ **Resolved (2026-12-07):** seven calendar days from creation, stored as `expires_at` ([changelog](../planning/changelog.md#2026-12-07--m4-decisions-approved-and-stage-a2-local-supabase)) | No longer blocks Invitation endpoints (M4 foundation) |
| ~~Invitation expiry persistence: stored `status = 'expired'` set in write transactions, by a scheduled job, or never stored (always derived), including how the one-pending-invitation index treats expired rows ([state transitions](#state-transitions)). Reads do not write in any option~~ **Resolved (2026-12-07):** an explicit stored `expired` status; reads stay side-effect-free, and write transactions expire stale pending invitations before allowing a replacement invitation ([changelog](../planning/changelog.md#2026-12-07--m4-decisions-approved-and-stage-a2-local-supabase)) | No longer blocks Invitation endpoints (M4 foundation) |
| ~~Audit attribution of system events such as invitation expiry: for example, a nullable `actor_profile_id` with an explicit actor type (`user` or `system`), or no separate audit entry because `status` and `expires_at` already record the expiry ([`audit_log`](#audit_log), [state transitions](#state-transitions))~~ **Resolved (2026-12-07):** nullable `actor_profile_id` with an explicit actor type (`user` or `system`); audit writes stay atomic with the change ([changelog](../planning/changelog.md#2026-12-07--m4-decisions-approved-and-stage-a2-local-supabase)) | No longer blocks Audit foundation and invitation endpoints (M4 foundation) |
| Whether ownership transfer and member removal are allowed while a family space is archived ([state transitions](#state-transitions)) | Membership endpoints (M4 foundation) |
| ~~What counts as the first financial record that locks a space's currency~~ **Resolved (2026-12-30):** the first persisted, currency-denominated financial object, a wallet with a zero opening balance included ([D2](technical-decisions.md#d2-family-roles-approved)) | No longer blocks M5; M5 and M6 must set the lock ([`spaces`](#spaces)) |
| Wallet `opening_date` semantics: records dated before it, and balances for dates before it ([wallet balances](#wallet-balances)) | Historical balances and transaction date validation (M5) |
| Monthly budget model: one standing limit or a limit per month | Budgets (M6) |
| Representation of goal "supported adjustments"; archiving or deleting goals | Savings goals and goal contributions (M6) |
| Legal and privacy-policy review: retention, erasure, backups, audit retention, export scope | Production deletion and export behaviour (before M10), not development |
