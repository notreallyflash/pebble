# M5 slice 2 — implementation specification

**Status:** frozen on 2027-01-02 as the specification for M5 slice 2. Written on branch `docs/m5-slice-2-decisions`, based on `origin/main` at `7642216`. Every decision below was agreed or adopted by the product owner by that date. One product decision is still open, and it does not block slice 2: what a request is answered with when its key was first used for a record the caller can no longer see ([section 13](#13-outside-this-slice)). A resolution is recommended there and is not implemented. No other product decision and no reading is open. Documentation only: no code, migration or test accompanies this document.

**Purpose:** the one source of truth for slice 2: categories, income and expense transactions, quick entry, and recent transactions. Where an older document disagrees, this one is the later decision; the older documents are brought into line under [section 14.4](#144-documentation-follow-up).

**How to read it:**

| Marker | Meaning |
|---|---|
| **C1 to C56** | A decision. Each is defined once, in the table of the section it belongs to. The numbers show the order in which decisions were taken, not their order in this document. |
| **Product** | A rule the user can observe, or one that governs money, permissions or scope. Changing it needs the product owner. |
| **Technical** | How a product rule is implemented or exposed: a mechanism, an API contract detail, a test approach. It may change in review as long as the product rule it serves still holds. |
| **T1 to T11** | A detail left to the implementation and settled in code review, within the constraint stated with it ([section 12](#12-technical-details-left-to-the-implementation)). |

## 1. Where the code stands

Inspected on 2027-01-02. Slice 2 builds on code that is not on `main`.

| Item | `origin/main` (`7642216`) | Draft pull request #13 (`feat/m5-wallets-foundation`, as reviewed at `245a1cd`) |
|---|---|---|
| Spaces, memberships, invitations, audit log | Merged (M4) | Same |
| `currency_locked_at` and the trigger that refuses a currency change once it is set | Merged (`e2a96f4c81d7`) | Same |
| `app.wallets`, `app.wallet_balances`, the wallet routes | Absent | Migration `a9d4c3f17b62`, `backend/app/finance/wallets.py`, `backend/app/api/wallets.py` |
| Currency gate `app.lock_space_currency` and `require_expected_currency` | Absent | `a9d4c3f17b62`, `backend/app/finance/currency.py` |
| Decimal places per currency, `require_currency_precision` | Absent | `backend/app/currencies.py`, `backend/app/money.py` |
| Categories, transactions, activity reads | Absent | Absent |

- Pull request #13 is an open draft. Its description says not to merge before its CI results are reviewed.
- Slice 2 therefore cannot start from `main` alone. "Slice 1" below means the code of pull request #13 ([section 14.1](#141-before-any-slice-2-code)).

## 2. Scope

| # | Kind | Decision |
|---|---|---|
| C1 | Product | **In scope:** seeded categories and category management; income and expense transactions created through quick entry; the date rules; opening-date changes; the transaction creation response; recent transactions. |
| C2 | Product | **Out of scope:** transfers, contributions, personally paid expenses, advanced insights and budgets. |
| C3 | Product | **Wallet archiving is out of scope.** It is a different subject from category archiving ([section 13](#13-outside-this-slice)). |
| C30 | Product | **Editing and deleting transactions are out of scope.** Slice 2 creates and reads transactions only. |

## 3. Dates

| # | Kind | Decision |
|---|---|---|
| C4 | Product | A transaction's date is stored as a plain date, `occurred_on`, exactly as entered. No time zone conversion on the way in or out. |
| C5 | Product | **Client:** the date defaults to the device's today, and the client blocks later dates. |
| C6 | Product | **Server:** a transaction date is accepted only up to the current calendar date in `Pacific/Kiritimati` (UTC+14, the first zone to reach each date, so no user's "today" is ever refused). |
| C31 | Technical | A later date is refused with `422`, problem type `future-date`. The response includes the latest date the server accepts. |
| C32 | Product | The same server limit applies to a wallet's `opening_date`, when a wallet is created and when the date is changed. A later date gets the refusal of C31. |
| C33 | Technical | One server-side calendar helper is the only place that answers "what is the latest accepted date". It takes its clock as a parameter, so tests set the time and never depend on the machine's clock or zone. |
| C7 | Product | A transaction dated before its wallet's opening date is refused with `409`, problem type `before-opening-date`. The response includes the wallet's opening date, which is the earliest date permitted. |
| C8 | Product | A transaction on the opening date is valid. It counts after the opening balance: the opening balance is what the wallet held at the start of that day. |

C32 changes the slice 1 wallet routes, which store `opening_date` as entered. The change is made in slice 2, on top of the merged slice 1.

## 4. Opening-date changes

| # | Kind | Decision |
|---|---|---|
| C9 | Product | An opening date cannot be moved to a date later than any existing transaction of that wallet. After every accepted change, no transaction of the wallet is dated before its opening date. |
| C10 | Product | Moving an opening date **earlier** requires the Owner and an opening balance supplied in the same request. The supplied balance may equal the stored one: the same amount may be the correct one. |
| C49 | Product | Moving an opening date **later**, where C9 allows it, requires the Owner and no supplied balance. |

- Only the Owner changes `opening_balance` or `opening_date`. Slice 1 already checks this in the backend and in the trigger `wallets_write_check`.
- Slice 1 drops submitted values that equal the stored ones before it looks at them. For C10 the request is judged by which fields were sent, not by which values differ.
- Transactions cannot be deleted in this slice (C30), so "existing transaction" in C9 means every transaction of the wallet.
- The lock these changes take is in [section 11](#11-locking-and-concurrency).

## 5. Categories

### 5.1 Seeded categories

| # | Kind | Decision |
|---|---|---|
| C11 | Product | Exactly twelve expense categories are seeded: the expense rows of the table below. |
| C12 | Product | Exactly four income categories are seeded: the income rows of the table below. |
| C45 | Product | Each seeded category has a stable semantic domain key, in lowercase `snake_case`, and an icon key, as in the table below. |
| C13 | Product | Spaces that already exist are backfilled. A new personal space and a new family space are each seeded inside the transaction that creates them. |
| C14 | Product | Seeding does not lock the space's currency. Categories are not financial records ([D2](technical-decisions.md#d2-family-roles-approved)). |

| Position | Type | Name | `domain_key` | `icon_key` |
|---|---|---|---|---|
| 1 | Expense | Groceries | `groceries` | `basket` |
| 2 | Expense | Eating out | `eating_out` | `utensils` |
| 3 | Expense | Transport | `transport` | `bus` |
| 4 | Expense | Housing | `housing` | `home` |
| 5 | Expense | Bills and subscriptions | `bills` | `receipt` |
| 6 | Expense | Health and personal care | `health` | `heart` |
| 7 | Expense | Shopping | `shopping` | `bag` |
| 8 | Expense | Entertainment | `entertainment` | `ticket` |
| 9 | Expense | Education | `education` | `book` |
| 10 | Expense | Travel | `travel` | `plane` |
| 11 | Expense | Gifts and donations | `gifts` | `gift` |
| 12 | Expense | Other expenses | `other_expenses` | `dots` |
| 1 | Income | Salary or wages | `salary` | `briefcase` |
| 2 | Income | Allowance | `allowance` | `wallet` |
| 3 | Income | Gifts received | `gifts_received` | `gift` |
| 4 | Income | Other income | `other_income` | `dots` |

- Both keys are semantic identifiers, not names of components in an icon library. Each client maps an icon key to its own icon.
- A domain key identifies the seeded category and does not change when the Owner renames it. Domain keys are distinct within a space; icon keys are not (`gift` and `dots` are each used twice).
- The two creation paths on `main` are both in `backend/app/spaces/spaces.py`: `open_personal_space` (`POST /v1/me/personal-space`) and `create_family_space` (`POST /v1/spaces`).
- Approved earlier and unchanged: a seeded row has `created_by` set to the space's creator and null idempotency columns ([database design, `categories`](database-design.md#categories)). The backfill follows the same rule.

### 5.2 Managing categories

| # | Kind | Decision |
|---|---|---|
| C15 | Product | The Owner manages categories: adds, renames and archives them. Members select them. In a personal space its Owner manages them. |
| C16 | Product | A category that is in use is archived, not deleted, so history keeps its label. An archived category cannot be chosen for a new transaction. |
| C42 | Product | No category can be permanently deleted in slice 2, used or unused. Archiving is the only way to remove one. Restoring an archived category is deferred: slice 2 has no restore. |
| C43 | Product | The names of **active** categories are unique within the same space and type, compared without regard to case. The rule applies when a category is added and when it is renamed. An archived category's name does not block the same name on an active one. |
| C44 | Product | Each space keeps at least one active category of each type: archiving the last active one of a type is refused. The two "Other" categories have no special protection; either may be archived while another active category of its type remains. |
| C18 | Product | Categories carry a semantic icon key, not an image or file name. A client that does not know a key shows the generic icon. |
| C46 | Product | A category the Owner adds has `domain_key = null` and `icon_key = generic`. Slice 2 has no icon picker, and a request to add or rename a category cannot set either key. |

Approved earlier and unchanged: a category the Owner adds carries a request ID, and a rename uses the category's `version` ([database design, `categories`](database-design.md#categories)). An archived space accepts no changes ([PRD section 13](../product/product-requirements.md#13-account-and-space-lifecycle)), so it accepts none to its categories.

### 5.3 Order of the category list

| # | Kind | Decision |
|---|---|---|
| C17 | Product | The categories the current user used recently are sorted first. |
| C47 | Product | **Recently used** means, for each transaction type separately, the four distinct categories of that type that the current user used most recently in the current space, ordered by the `created_at` of that user's transactions, latest first. No date window applies. The remaining active categories of the type follow in catalogue order. |
| C52 | Product | **Catalogue order:** seeded categories keep their predefined position (the table in 5.1). Added categories follow them, ordered by `created_at` ascending, then `id` ascending. |

- **Tie-break (technical):** when two of the user's transactions have the same `created_at`, the one with the higher transaction `id` counts as the later use (`id` descending). The order is therefore the same on every read.
- Only active categories appear in the list, so an archived category is skipped and does not take one of the four places of its type.

## 6. Quick entry

| # | Kind | Decision |
|---|---|---|
| C19 | Product | Quick entry asks the user for three things: amount, type and category. |
| C20 | Product | Date and wallet are prefilled. The note is optional. The amount keypad appears first. |
| C21 | Product | The last wallet the user selected is remembered per device and per space, on the device ([D13](technical-decisions.md#d13-quick-add-default-wallet-approved)). |
| C22 | Product | The server never selects a wallet by itself. A creation request names its wallet; the wallet list is in a fixed order and marks no default. |

Approved earlier and unchanged: with exactly one active wallet the client selects it; with several and none used before, the user must choose ([PRD, quick entry](../product/product-requirements.md#5-functional-requirements)).

## 7. Currency and precision

| # | Kind | Decision |
|---|---|---|
| C23 | Product | Every creation of a monetary record requires `expected_primary_currency`. |
| C24 | Technical | The creation takes the space lock before it inserts any monetary record, through the slice 1 gate (`app.lock_space_currency`, reached by `require_expected_currency`). |
| C25 | Product | If the space's currency differs from the expected one, the answer is `409 currency-changed` and nothing is written. |
| C26 | Product | The first qualifying monetary object that is created successfully locks the currency permanently. If that creation is rolled back, the currency stays unlocked. |
| C27 | Product | An amount may have no more decimal places than its currency has in ISO 4217. Nothing is rounded. A currency code that is not in the list has no default: it is an error. |
| C34 | Technical | Every monetary write uses the one shared validator, `app.money.require_currency_precision`. Every monetary write path has its own tests for it. |
| C35 | Technical | No precision trigger or other database check is added unless a real bypass of the validator is shown. None has been ([appendix](#appendix-currency-precision-evidence)). |

In slice 2 the monetary write paths are transaction creation and the opening-balance change.

## 8. Creating a transaction

| # | Kind | Decision |
|---|---|---|
| C28 | Product | One response returns together: the created transaction, the affected wallet's balance, the currency, and any warnings. |
| C36 | Technical | The contract is explicit: these four parts are named fields of the response schema in `backend/openapi.json`, and every problem type the route can return is declared there. |

**The request** carries `client_request_id`, the type (`income` or `expense` only), the amount, the category, the wallet, `occurred_on`, `expected_primary_currency` and an optional note. It has no field for a payer or a funding source (C2), and no way to leave the wallet to the server (C22).

**Who may create:** any active member of the space ([D2](technical-decisions.md#d2-family-roles-approved)). A non-member or a former member gets `404`. `created_by` is the caller, never a value from the request.

**A first creation is refused, and writes nothing, for:**

| Cause | Answer |
|---|---|
| Amount of zero or below; more decimal places than the currency has (C27) | `422` validation error |
| Date after the server's limit | `422 future-date` (C31) |
| Date before the wallet's opening date | `409 before-opening-date` (C7) |
| Another currency than expected | `409 currency-changed` (C25) |
| Archived space | `409 space-archived`, as in slice 1 |
| Archived category (C16); category of the other type; wallet or category not in this space | Named under [T6](#12-technical-details-left-to-the-implementation) |

**What a creation writes**, all in one savepoint: the transaction, its audit entry (attributed to the caller, and without the note, which is free text) and its receipt (C48).

**The response** refers to the wallet and the category by ID and carries no field that can change after creation. The balance is computed by `app.wallet_balances` after the insert. A negative balance is allowed and is reported as the warning `negative_balance`, never as an error ([D5](technical-decisions.md#d5-balances-approved)).

## 9. Retries and the transaction receipt

| # | Kind | Decision |
|---|---|---|
| C37 | Product | A repeated request with the same key and the same content, whose first attempt created the transaction, returns **the original successful response as it was**: the same transaction, and the balance and warnings of that moment, not today's. Nothing new is written. The latest balance comes from a separate read of the wallet. |
| C38 | Technical | On a repeat the server first checks the caller's **current** authorisation (an active member of the space; otherwise `404`), then compares the request fingerprint (`client_request_hash`) with the stored one, then returns the stored response with `200` and `Idempotent-Replayed: true`. A different fingerprint under the same key is `409 idempotency-key-reuse`. State that changed since the first attempt (an archived category, a moved opening date, an archived space, a later calendar date) does not turn a repeat into a refusal: the checks of section 8 apply to a first creation only. |
| C48 | Technical | **The original balance and warnings are kept in a separate, immutable transaction-receipt table**, one row per created transaction. `app.transactions` has no balance column. |
| C53 | Technical | **Order of a creation request**, so that two identical requests sent together give one transaction and one response: (1) authorise; (2) look the key up; (3) if it is not there, take the space lock; (4) look the key up again, in a new statement; (5) only then apply the checks of section 8 and insert. Both lookups are by creator and key across all of the creator's spaces, never narrowed to the space of the request, because the unique constraint on `(created_by, client_request_id)` is creator-wide. That constraint stays as the last safeguard: it is what decides a race between two spaces, whose locks do not wait for each other. |

**The receipt table (C48):**

- **Why a table of its own:** there is no idempotency table today. Each created row carries its own key and fingerprint, and nothing stores a response. The balance at the moment of creation cannot be recomputed later, because other transactions and a corrected opening balance change it, so it has to be stored. Storing it on the transaction would put a derived wallet balance on the financial record, beside the one authoritative source.
- **Content:** the transaction's `id` and `space_id` (primary key, and a composite foreign key to the transaction), the wallet balance returned (`NUMERIC(19,4)`), the warnings returned, and `created_at`. Names are settled under [T10](#12-technical-details-left-to-the-implementation).
- **Written once:** inserted in the same savepoint as the transaction and its audit entry. A transaction never exists without its receipt, and a failed or lost creation leaves neither.
- **Immutable:** the runtime role may insert and read a receipt, and can neither update nor delete one.
- **Row-level security** is enabled, as on every `app` table: only active members of the space read a receipt, and a receipt is inserted only for a transaction the caller created.
- **The key and fingerprint stay on `app.transactions`**, as on every other created table. `insert_or_replay` in `backend/app/idempotency.py` and the approved [table-by-table model](database-design.md#idempotency-by-table) are unchanged.
- **Never a balance source:** no balance is computed from a receipt. `app.wallet_balances` stays the only source ([D5](technical-decisions.md#d5-balances-approved)).
- **A repeat that finds a transaction without a receipt** is a server error. The server never rebuilds a response from today's balance.

**Why the repeat is exact:** it is built from the transaction row, which cannot change in this slice (C30); the space's currency, which the creation locked (C26); and the receipt.

**Why C53 has two lookups:** the first lets a repeat of a finished request return without taking the space lock, and without being refused because the space was archived meanwhile. The second is needed because the first request may have committed while the second waited for the lock; only a new statement sees that. Creations in a space run one after the other (C51), so the second lookup is conclusive, and both answers come from the same receipt.

**Effect on the approved idempotency contract:** the [contract](system-architecture.md#idempotency-contract) says a repeat returns "the original record (in its current state)". For transaction creation, C37 replaces that with the original response. Every other create keeps the approved wording.

## 10. Recent transactions

| # | Kind | Decision |
|---|---|---|
| C41 | Product | "Recent activity" in this slice means the space's recent **transactions**. It is not the audit-based change history (D8) and shows no security history. Order: `occurred_on` descending, then `created_at` descending. |
| C50 | Technical | The final tie-break is `id` descending, so two transactions with the same date and the same `created_at` always come in the same order. |

- Every active member of the space reads it; a non-member or a former member gets `404`. It never shows another space's records.
- Each entry names its category also when that category has since been archived (C16).

## 11. Locking and concurrency

| # | Kind | Decision |
|---|---|---|
| C29 | Product | Creating a transaction and changing a wallet's opening date share the same wallet-row lock, so that no interleaving leaves a transaction dated before its wallet's opening date. |
| C39 | Technical | **Lock order: the space row first, the wallet row second.** Every path that needs both takes them in this order. |
| C51 | Technical | **The space lock serialises monetary creations; no exclusive wallet lock is added.** `app.lock_space_currency` takes `FOR NO KEY UPDATE` on the space row for every monetary creation, whether or not the currency is already locked, and the lock is held until the request's transaction ends. Creations in one space therefore run one after the other, and the balance in the response (C28) and in the receipt (C48) includes every transaction committed before it. |
| C54 | Technical | **Wallet lock for a creation: `FOR SHARE` on the wallet row**, held to the end of the request transaction. It is the weakest row lock that conflicts with an update of `opening_date` or `opening_balance`; the lock a foreign key takes does not. |
| C55 | Technical | **Wallet lock for an opening-date or opening-balance change: `FOR NO KEY UPDATE` on the same row, taken before the check**, with the Owner's own rights. It is the lock the update needs anyway; taking it first avoids strengthening a lock later. This path takes no space lock. |
| C56 | Technical | **Both locks are taken outside any savepoint.** A lock taken inside a savepoint is released when that savepoint is rolled back, and `insert_or_replay` rolls its savepoint back on a lost race. |
| C40 | Technical | **A Member takes the wallet lock through a narrow database function, and wallet permissions are not weakened.** The function is `SECURITY DEFINER`, owned by `pebble_owner`, with an empty `search_path`, its own check of the caller's active membership, and no `PUBLIC` execute. |

**The two paths:**

1. **Creating a transaction:** authorise; first key lookup; space lock (C24); second key lookup (C53); wallet lock (C54), which returns `opening_date`; the checks of section 8; then, in one savepoint, the transaction, its audit entry and its receipt.
2. **Changing an opening date or an opening balance:** wallet lock (C55); then the check of the wallet's transactions against the new date, in a statement that starts after the lock is held; then the update.

**Why this is safe:**

- **The check follows the lock.** Under READ COMMITTED a statement sees only what was committed when it started. A check made before a lock wait would miss what the other transaction committed meanwhile.
- **No deadlock.** A creation takes the space, then the wallet (C39). A change takes the wallet only. No path takes the wallet first and the space second. Two creations never hold the share lock on one wallet together, because the space lock admits one at a time.
- **The balance is safe against a corrected opening balance:** that update waits for the share lock, or the creation waits for the update.

**What C51 rests on** (inspected in pull request #13 and on `main`):

- The gate function in migration `a9d4c3f17b62` locks the space row for every active member who calls it; it does not skip the lock when the currency is already locked.
- `backend/app/db/session.py` runs one explicit transaction per request and commits after the endpoint has returned and the response has been built. Row locks last until then.
- `create_wallet` calls the gate before `insert_or_replay` opens its savepoint (C56).
- If a later change lets creations in one space run side by side, or lets a monetary creation skip the gate, the wallet lock of C54 has to be reconsidered in that same change.

**The wallet-lock function (C40):**

- **Why it is needed:** the slice 1 policy `wallets_update` lets only the Owner or the wallet's creator update a wallet, and PostgreSQL applies a table's update policies to `SELECT … FOR SHARE` as well. A Member's own lock request on another member's wallet finds no row. A database test proves this ([section 14.2, step 8](#142-acceptance-criteria)).
- **What it does:** it checks the caller's active membership, before taking the lock and again in a new statement after it, as the gate does. It locks one wallet with `FOR SHARE`, only if that wallet belongs to the given space. It returns the wallet's `opening_date`, which every member may already read, and nothing else. It writes nothing. For a non-member, an unknown wallet or a wallet of another space it returns nothing.
- **How it is secured:** fully qualified names and no dynamic SQL; `EXECUTE` revoked from `PUBLIC` and granted to `pebble_backend` only.
- **What does not change:** `wallets_update`, the column grants and `wallets_write_check`. A Member still cannot update a wallet they did not create, and still cannot change any opening balance or date. The gate function of slice 1 is not altered.

**Gap in slice 1 that slice 2 closes:** `update_wallet` reads the wallet without a lock and relies on the `version` comparison. That does not see a transaction inserted meanwhile.

## 12. Technical details left to the implementation

No product decision and no reading is open. The items below are implementation choices. Each is settled in code review and must satisfy the constraint beside it. One that turns out to need a product decision is raised with the product owner and recorded here first; it is not answered by the implementation alone.

| # | Detail | Constraint |
|---|---|---|
| T1 | Where the `Pacific/Kiritimati` offset comes from (C33) | The helper does not depend silently on the operating system's time zone data; `backend/pyproject.toml` declares none today. Declare the dependency or avoid needing it. A test pins the result |
| T2 | Field names for the dates in the `future-date` and `before-opening-date` responses | Declared in `backend/openapi.json` (C36) |
| T3 | Where the sixteen seeded rows are defined | The forward-only backfill carries its own fixed copy; the application has the list for new spaces; a test fails if they differ |
| T4 | Release order of the migration and the seeding code | No hosted database exists, so they ship together and no space is created between them. Looked at again if a hosted database exists first |
| T5 | **Optional database backstop:** a trigger on transactions that refuses, for every role, a transaction in a space whose currency is not locked, or one dated before its wallet's opening date, as `wallets_write_check` does for wallets | A second line of defence, not a replacement for sections 8 and 11. If added, it takes no lock that could break the order of C39 |
| T6 | Problem types not yet named: a refused opening-date move (C9); an earlier move without a balance (C10); an archived category; a category of the other type; a wallet or category not in the space; a duplicate active name (C43); archiving the last active category of a type (C44) | Convention on `main`: `409` with a type naming the conflicting state, `422` for a request invalid in itself. Each is declared in `backend/openapi.json` |
| T7 | Page size of the recent-transactions read | Stated in the contract. The order is C41 and C50 |
| T8 | How names are compared without regard to case (C43) | After the trimming and normalisation names already get. Enforced by the database, so two simultaneous requests cannot both succeed |
| T9 | How C44 holds when two archive requests arrive together | They cannot both succeed if that would leave no active category of the type |
| T10 | Final names of the receipt table, its columns and the wallet-lock function; how the warnings are typed; the exact text of the receipt's policies | The rules of C48 and C40 hold as written; only names and forms are free |
| T11 | Whether the category list delivers the recent four inside the list or as a separate read; the maximum length of the note; the answer to a repeated archive request | The order is that of section 5.3. The note follows the cleaning rules names get. A repeated archive returns the same success and writes nothing, as other state changes do |

## 13. Outside this slice

Not built in slice 2. Recorded so that nothing is lost or mixed in.

- **Transfers, contributions, personally paid expenses, insights and budgets** (C2).
- **Editing and deleting transactions** (C30). The work that adds them decides what a repeat returns for a changed transaction (C37), and whether a deleted transaction still counts for C9.
- **Wallet archiving** (C3). Slice 1 has the columns `archived_at` and `archived_by` on `app.wallets`, but no route archives a wallet and the runtime role cannot update those columns. The approved rule that an archived wallet accepts no new records is built and tested with wallet archiving.
- **Deleting and restoring categories** (C42), including whether a restored name may collide with an active one (C43).
- **An icon picker** (C46).
- **The balance for a date before a wallet's opening date** ([database design, open items](database-design.md#open-items)). Slice 2 exposes no historical balance.
- **A key whose original record the caller can no longer see** (`ReplayTargetUnavailable` in `backend/app/idempotency.py`, open since T2, answered as a server error). C38 answers a former member of the request's own space with `404` first. It can still arise when a key first used in one space is sent again in another space after the caller left the first: only a client fault produces that, since a key is generated per action. Nothing is written in that case. **Open product decision:** what that request is answered with. **Recommended resolution, agreed in principle by the product owner on 2027-01-02 and not yet adopted or implemented:** `409 idempotency-key-reuse`, with nothing of the original record in the answer. It is accurate, because a record the caller cannot see under this constraint is always in another space and so has another fingerprint, and it tells the caller only that they used this key before, which they already know. Until it is adopted as a decision and implemented in a change of its own (`insert_or_replay` and the unit test that asserts the present behaviour), the server error stays and slice 2 does not change it.
- **Bringing wallet creation into line with C38.** Slice 1's `create_wallet` runs the gate before it looks for a repeat, so a repeat sent after the space was archived gets `409 space-archived`. This is a follow-up after pull request #13 is merged, not a change to that pull request.

## 14. Gates and acceptance criteria

### 14.1 Before any slice 2 code

1. Pull request #13 is reviewed, its CI result is read (both migration paths, the database and integration suites) and it is merged. Slice 2 branches from that `main`.
2. If that review changed the gate function, the wallet policies or `insert_or_replay`, sections 9 and 11 are checked against the merged code before work starts.

### 14.2 Acceptance criteria

In the order the work is built. Slice 2 is accepted when every item is met.

1. **Schema and backfill** (C11 to C14, C40, C45, C48; T3, T4, T10)
   - Forward-only Alembic revisions after `a9d4c3f17b62`, run as `pebble_owner`, each with a `lock_timeout` and postcondition checks, as the existing revisions have.
   - They apply from an empty database, stepwise, and on a database that already holds spaces (active and archived), wallets, and locked and unlocked currencies.
   - Afterwards every existing space has exactly the sixteen categories of section 5.1, each with its name, type, position, `domain_key` and `icon_key`, with `created_by` the space's creator and null idempotency columns.
   - The backfill changes no space's `currency_locked_at` or `version`.
   - `app.transactions` has no balance column. The receipt table exists with row-level security; the runtime role can insert and read it and cannot update or delete it.
   - The wallet-lock function exists with the owner, security settings and grants of C40.
   - No function in `app` is executable by `PUBLIC`, and the runtime role cannot delete a category, a transaction or a receipt.
2. **Seeding new spaces** (C13, C14)
   - A new personal space and a new family space each have the same sixteen categories when the request returns.
   - Repeating either request adds none. A failed creation leaves none.
   - A new space is still unlocked, and its Owner can still change its currency.
3. **Category management** (C15, C16, C18, C42 to C46; T6, T8, T9, T11)
   - The Owner adds, renames and archives. A Member gets `403`; a non-member and a former member get `404`. An archived space accepts none of the three.
   - Every active member lists the categories. Row-level security mirrors all of this, with database tests, and categories never cross between spaces.
   - Adding is idempotent by request ID. A rename with a stale `version` gets `409 stale-version`.
   - Each add, rename and archive writes one audit entry, without the name.
   - No route deletes or restores a category.
   - A second active category with the same name in the same space and type is refused whatever the letter case, on add and on rename, also for two simultaneous requests. The same name is accepted in the other type, in another space, and when the earlier one is archived.
   - Archiving the last active category of a type is refused, also for two simultaneous requests. "Other expenses" and "Other income" can be archived while another of their type is active.
   - An added category has `domain_key = null` and `icon_key = generic`; no request can set either. A renamed seeded category keeps both keys.
4. **Calendar helper and wallet dates** (C6, C9, C10, C31 to C33, C49, C55; T1, T2, T6)
   - The helper gives the current date in `Pacific/Kiritimati` from a clock passed to it. Tests set the clock, including the hours in which Kiritimati is a day ahead of UTC, and none reads the machine's clock.
   - An `opening_date` after that date is refused with `422 future-date` and the latest accepted date, on wallet creation and on change.
   - A move past an existing transaction is refused and changes nothing.
   - A move earlier succeeds only for the Owner and only with a balance in the request; an equal balance is accepted. A move later succeeds for the Owner without one.
   - A changed opening balance passes `require_currency_precision` (C34).
   - The audit entry records the old and new date and balance.
5. **Creating a transaction** (C4, C7, C8, C22 to C28, C34 to C36; T2, T6)
   - Any active member creates; `created_by` is the caller. A non-member and a former member get `404`.
   - Only income and expense are accepted; a payer or a funding source is not.
   - Accepted dates: the opening date itself, and the current date in `Pacific/Kiritimati`. A stored date is returned unchanged.
   - Every refusal in the table of section 8 gives the stated answer and writes nothing: no transaction, no receipt, no audit entry, no currency lock.
   - `expected_primary_currency` is required. A mismatch is refused before and after the currency is locked.
   - The first transaction in an unlocked space locks its currency; a rolled-back creation does not.
   - Precision is tested for a currency with no, two and three decimal places: the limit is accepted, one place more is refused, nothing is rounded. No database check of precision is added.
   - A successful creation writes the transaction, one audit entry without the note, and one receipt.
6. **Balances and the response** (C28, C36)
   - `app.wallet_balances` stays the one place that computes a balance, extended for income and expense: opening balance + income − expenses, exact for decimals. It never reads a receipt.
   - The response names the transaction, the wallet balance, the currency and the warnings, refers to the wallet and the category by ID, and carries no field that can change after creation.
   - A negative balance is allowed and returned as `negative_balance`.
   - The balance in a first response equals a read of the wallet made straight after it.
7. **Retries** (C37, C38, C48, C53, C56)
   - Same key, same content: `200`, `Idempotent-Replayed: true`, one transaction, one receipt, one audit entry.
   - The repeat returns the first response unchanged, with its original balance and warnings, after a later transaction, a corrected opening balance, an archived category, an archived space or a later calendar date. A read of the wallet returns the latest balance.
   - Same key, different content: `409 idempotency-key-reuse`.
   - A repeat by a former member gets `404` and no stored data.
   - Two identical requests at once: one transaction and one receipt, and both answers carry the same body. The same when the second arrives before the first has committed. If the first is rolled back, the second creates.
   - The same key sent to two spaces of the same creator, one after the other and at once on two connections: one transaction in one space; the other request gets `409 idempotency-key-reuse`, writes nothing and leaves its space's currency unlocked if it was unlocked.
8. **Locking and concurrency** (C29, C39, C40, C51, C54 to C56; T5), on PostgreSQL with two real connections
   - A creation waiting for an opening-date change that would exclude it is refused after the wait.
   - An opening-date change waiting for a creation it would strand is refused after the wait.
   - Where the two do not conflict, both succeed. No run deadlocks.
   - Two simultaneous creations in one space wait for each other, in the same wallet and in different wallets; where they share a wallet, the second balance includes the first transaction.
   - A corrected opening balance and a simultaneous creation: the creation's balance is the one before or the one after the correction, and equals a read of the wallet taken at that point.
   - A creation that loses an idempotency race still holds its space and wallet locks until its request ends.
   - A Member's own `SELECT … FOR SHARE` on another member's wallet finds no row. Through the lock function the same Member creates a transaction in that wallet, and still cannot update it.
   - The lock function returns nothing for a non-member, a former member and a wallet of another space, and it sees a membership that ended during the wait.
   - Both orders of the race between a first transaction and a currency change are safe, as tested for wallets in slice 1.
9. **Category order** (C17, C47, C52; T11)
   - For each type, the current user's four most recently used distinct categories of that type come first, by the `created_at` of that user's transactions in that space, latest first, with transaction `id` descending as the tie-break. Four recent expense categories do not reduce the four recent income categories.
   - Another member's use, use in another space, and archived categories do not count.
   - No date window: a category used long ago still counts if it is among the four of its type.
   - The rest follow in catalogue order: seeded categories by position, then added ones by `created_at` ascending, then `id` ascending. The order is the same on every read.
10. **Recent transactions** (C41, C50; T7)
    - Ordered by `occurred_on` descending, `created_at` descending, `id` descending; the same on every read.
    - Active members only; never across spaces. A new transaction appears at once.
    - An entry whose category was archived still shows its name.
    - No audit or security data in it.
11. **API contract** (C36)
    - `backend/openapi.json` is regenerated and the drift check passes.
    - Every new route declares its security, its success bodies (including the `200` repeat of a creation) and each problem type it can return: `currency-changed`, `before-opening-date`, `future-date`, `idempotency-key-reuse`, `stale-version`, `space-archived`, and those named under T6.
    - Amounts are decimal strings everywhere.
12. **Scope check** (C2, C3, C30, C42, C46): nothing listed in section 13 was built or changed.

### 14.3 Working limits

- Zero spending: nothing that can start billable usage, in CI or elsewhere.
- The 2.5 GB memory guard stays in force for local runs.

### 14.4 Documentation follow-up

Not part of this document's change. Until it is done, these documents show the older state:

| Document | Change |
|---|---|
| [Technical decisions, D7](technical-decisions.md#proposed-default-category-list) | Replace the proposed fifteen-item expense list with section 5.1, mark it approved, and update the status line at the top; add the rules of sections 5.2 and 5.3 |
| [Database design](database-design.md) | `categories`: `domain_key`, `icon_key`, position, the uniqueness of active names, no deletion. `transactions`: the date rules. New: the transaction-receipt table (C48) and the wallet-lock function (C40, C54). Wallets: the upper limit on `opening_date`. Wallet balances: replace "Opening date (not yet specified)" with C7 to C10 and C49. Idempotency by table: the repeat response for transactions. Open items: close the category list; narrow the `opening_date` item to balances before that date |
| [System architecture, idempotency contract](system-architecture.md#idempotency-contract) | The order of C38 and C53, and for transaction creation the original response in place of "the original record (in its current state)" (C37) |
| [PRD](../product/product-requirements.md), sections 5 and 11 | The category list is no longer "proposed, pending approval" |
| [User flows, F2](../design/user-flows.md#f2-quick-add-transaction) | The date field gains the server limit (C6, C31) and the opening-date refusal (C7); "recent first" gains the definition of C47 |
| [Milestones](../planning/milestones.md) and [changelog](../planning/changelog.md) | Slice 2 scope and the decisions of 2027-01-02 |

## Appendix: currency precision evidence

The review concern behind C34 and C35: the precision rule is checked in Python only. Findings on pull request #13, as reviewed at `245a1cd` (`main` has no monetary write path at all):

| Question | Evidence |
|---|---|
| Which statements write a monetary column? | Two, both in `backend/app/finance/wallets.py`: `_INSERT` (in `create_wallet`) and `_UPDATE` (in `update_wallet`). No other module names `app.wallets`. |
| Do both pass the validator? | Yes. Both call `_require_precision`, which calls `require_currency_precision`, which calls `app.currencies.decimal_places`. |
| Is an unknown code given a default? | No. `decimal_places` raises, and nothing is stored. |
| Can the currency differ from the one checked? | No. Creation checks against the expected currency, and the gate then refuses any other. A correction checks against a currency that is already locked and cannot change. |
| Is that a structural guarantee? | No. It holds because each path was written to call the validator. The column is `NUMERIC(19,4)` for every currency and no trigger looks at decimal places. |

No path bypasses the validator, so there is no ground for a trigger or for refactoring slice 1. The protection against a forgotten call is C34: tests on every monetary write path. The balance in a receipt (C48) is computed by the database from amounts that already passed the validator; it is not an amount a user enters. A database check is reconsidered only on evidence of a bypass, or when something other than the API starts to write amounts.
