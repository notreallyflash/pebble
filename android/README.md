# android

Kotlin and Jetpack Compose Android app: the primary, full-featured client ([system architecture](../docs/architecture/system-architecture.md#android)).

**Status:** first finance journey, in review (draft pull request #15). The app signs in, opens the personal space, and records money against the real API: wallets with balances, a new wallet, income and expense quick entry with category and wallet selection, and recent transactions. It builds in CI, its unit tests pass, and its HTTP client and the logic behind every screen pass a journey against a real backend in CI. The screens themselves have **not yet been run on a device or emulator**; see [What is and is not verified](#what-is-and-is-not-verified).

Application ID and namespace `com.notreallyflash.pebble`; minimum SDK 26 (approved 2026-12-07, [changelog](../docs/planning/changelog.md#2026-12-07--m4-decisions-approved-and-stage-a2-local-supabase)).

## What is built

| Screen | What it does | API |
|---|---|---|
| Sign in (P03) | Email and password of an existing account. The opaque session token is stored encrypted under an Android Keystore key and is excluded from backup and device transfer | `POST /v1/auth/android/sign-in`, `DELETE /v1/auth/session` |
| Currency | Shown once, when the account has no personal space yet | `GET /v1/me/spaces`, `POST /v1/me/personal-space` |
| Home (P05) | Greeting, space and currency, total balance with each wallet's share, add action, the five most recent entries | `GET .../wallets`, `GET .../transactions` |
| Activity (P06, list only) | Up to the 100 most recent income and expense entries | `GET .../transactions?limit=100` |
| Wallets (P09) | Wallets with balances and the negative-balance warning | `GET .../wallets` |
| Add wallet (P11) | Name, opening balance, opening date | `POST .../wallets` |
| Add transaction (P07, income and expense) | Type, amount, category (recent first, as the server orders them), wallet, date, note | `GET .../categories`, `POST .../transactions` |

Rules the app follows:

- **Money** is `BigDecimal` from the API's decimal strings to the screen and back. The device never adds up a balance: every balance on screen is the server's figure.
- **One request per entry.** A form's `client_request_id` is made when the form opens and sent with every attempt. Before a transaction request leaves, the entry and its key are written to the device and removed only when the server has answered. After a lost answer, or if the app is closed first, the form returns with the same key, so saving again returns the first result instead of a second transaction ([idempotency contract](../docs/architecture/system-architecture.md#idempotency-contract)).
- **An unsent entry belongs to its account.** It survives a session the server ended, so it can still be sent under its key after signing in again. Signing out, or another account signing in on the device, removes it. Only a `4xx` answer counts as a refusal that wrote nothing; no answer, a `5xx` and anything else unexpected leave the outcome unknown and keep the entry and its key.
- **Default wallet** ([PRD](../docs/product/product-requirements.md#5-functional-requirements)): the only wallet, else the one last used in that space on this device, else the user chooses. Never an arbitrary one.
- **Refusals** are shown from the server's problem details, at the field they concern where the problem type names one (`before-opening-date`, `future-date`, `category-archived`, `unknown-wallet`, `validation-error`).

## Design

Colours, type, spacing, radii, components and icons are those of the approved Figma page "Pebble — Visual Direction v2" ([design resources](../docs/design/design-resources.md), [rollout plan](../docs/design/visual-direction-v2-rollout-plan.md)): `ui/theme/PebbleTheme.kt` holds the tokens under their Figma names, `ui/components/` the components. Icons in `res/drawable` are the Figma icon set exported as vectors with their paths unchanged. Poppins and Manrope are bundled under the SIL Open Font License (`licenses/`).

Home follows the approved Android pilot. Not every screen has an approved high-fidelity design yet (rollout phases 2 and 3 have not been designed); those screens are assembled from the approved components and tokens only and are expected to change when their designs are approved:

- **Left out until there is something behind them:** the month's income and spending cards, the Transfer action and the Insights tab of the pilot.
- **Not designed yet, built from approved parts:** the type selector, category and wallet pickers, the wallet list and form, sign in, the currency question, loading and empty states.
- **No invented icons:** a category whose icon the design has not drawn shows its initial.
- The approved logo is not installed (it needs separate approval); the app uses the system's default launcher icon.

## Build

The API client is generated from [`backend/openapi.json`](../backend/openapi.json) on every build (`app/build.gradle.kts`) and is never committed.

```
cd android
./gradlew assembleDebug testDebugUnitTest
```

Requires JDK 17 and the Android SDK (platform 36). CI runs the same command. `JourneyTest` is skipped unless `PEBBLE_JOURNEY_URL`, `PEBBLE_JOURNEY_EMAIL` and `PEBBLE_JOURNEY_PASSWORD` name a backend and an account that has no personal space yet; CI provides one with `infra/local/journey_server.py`, which refuses to run anywhere else because it adds an account with a known password.

The debug build talks to `http://10.0.2.2:8000`, which is the emulator's name for the computer it runs on; plain HTTP is allowed for that address in debug builds only. To use another backend: `./gradlew assembleDebug -Ppebble.apiBaseUrl=https://…`. To run the backend locally, see the [backend README](../backend/README.md). There is no hosted backend yet (transition phase T6).

## What is and is not verified

Verified in CI ([workflow](../.github/workflows/android.yml)), on every pull request that touches `android/`, `backend/` or `infra/`:

- **Build, unit tests and Android Lint.** The debug app compiles against the client generated from the current OpenAPI document, and Lint errors fail the build. Unit tests cover money and dates, problem details, the HTTP client against a local mock server, and the wallet and entry forms (default wallet, when Save is allowed, one key per entry, an unsaved entry restored with its key, refusals shown at their field).
- **Journey against the real backend** (`JourneyTest`). The job starts the backend on a disposable PostgreSQL 17 and PgBouncer stack with every migration applied and runs the app's own HTTP client and view models against it, with nothing faked: a wrong password is refused; sign in; the currency question and the personal space; an empty overview; a wallet opened with 1,000.00; an expense of 42.80 (balance 957.20); income of 3,200 (balance 4,157.20); the expense sent again under its key returns the first transaction and its balance of 957.20; an entry dated before the wallet opened is refused at the date; the overview shows the server's total and both entries, newest first; after signing out the old token is refused.

Not verified:

- **No run on a device or emulator.** The Compose screens have not been looked at on a phone, compared with the Figma frames on a device, or operated by hand. Layout, keyboard behaviour, fonts and the date picker are unverified until that is done. The journey above drives the view models, not the screens.
- **The Keystore token store** runs only on a device and has no test.
- **State after the system ends the app in the background:** what was typed into a form and not yet sent is lost (the view models keep no saved state). An entry that was sent is kept, as above.

## Verifying on a device

Nothing below has been done yet. It needs a decision first, because the only local backend database is the existing `pebble-local` one, which would have to be started and migrated to the current revision.

What a run needs:

| Step | Memory it needs | Notes |
|---|---|---|
| Build the debug APK (`./gradlew assembleDebug`) | about 2.5 to 3 GB while it runs | The Gradle daemon is capped at 1.5 GB (`gradle.properties`); the Kotlin compiler runs beside it. `./gradlew --stop` afterwards gives the memory back |
| Emulator (`Medium_Phone_API_36.0`, the one installed) | about 3 GB | Not needed with a phone connected over USB |
| Backend (`dbctl.py up`, then `uvicorn`) | about 0.5 GB | PostgreSQL 17, PgBouncer and Mailpit in the `pebble-local` Compose project |

With an emulator, the debug build already points at `http://10.0.2.2:8000`. With a phone over USB: build with `-Ppebble.apiBaseUrl=http://localhost:8000` and run `adb reverse tcp:8000 tcp:8000`, so the phone reaches the computer's backend without any network exposure.

The account to sign in with has to exist and be verified; the app has no registration yet.


## Not built yet

Registration, verification and password reset; space switching and family spaces; transfers and contributions; editing or deleting a transaction; wallet editing and archiving; category management; search and filters; budgets, goals, insights; settings. Texts are in English in the code, not in string resources.

## Never commit

`local.properties`, signing keys (`*.jks`, `*.keystore`, `keystore.properties`) or `google-services.json`; all are ignored.
