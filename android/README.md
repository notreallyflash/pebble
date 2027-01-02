# android

Kotlin and Jetpack Compose Android app: the primary, full-featured client ([system architecture](../docs/architecture/system-architecture.md#android)).

**Status:** first finance journey, in review. The app signs in, opens the personal space, and records money against the real API: wallets with balances, a new wallet, income and expense quick entry with category and wallet selection, and recent transactions. It builds and its unit tests pass in CI. It has **not yet been run on a device or emulator against a running backend**; see [What is not verified](#what-is-not-verified).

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

Requires JDK 17 and the Android SDK (platform 36). CI runs the same command on every pull request that touches `android/` or the OpenAPI document ([workflow](../.github/workflows/android.yml)).

The debug build talks to `http://10.0.2.2:8000`, which is the emulator's name for the computer it runs on; plain HTTP is allowed for that address in debug builds only. To use another backend: `./gradlew assembleDebug -Ppebble.apiBaseUrl=https://…`. To run the backend locally, see the [backend README](../backend/README.md). There is no hosted backend yet (transition phase T6).

## What is not verified

- **No run on a device or emulator.** The build and the unit tests pass; the screens have not been looked at on a phone, compared with the Figma frames on a device, or used against a running backend. Layout, keyboard behaviour, fonts and the date picker are unverified until that is done.
- **The HTTP layer is tested against a local mock server** that answers in the documented shapes (`HttpBackendTest`), not against the real backend.
- The Keystore token store runs only on a device and has no test.

## Not built yet

Registration, verification and password reset; space switching and family spaces; transfers and contributions; editing or deleting a transaction; wallet editing and archiving; category management; search and filters; budgets, goals, insights; settings. Texts are in English in the code, not in string resources.

## Never commit

`local.properties`, signing keys (`*.jks`, `*.keystore`, `keystore.properties`) or `google-services.json`; all are ignored.
