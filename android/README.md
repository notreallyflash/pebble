# android

Kotlin and Jetpack Compose Android app: the primary, full-featured client ([system architecture](../docs/architecture/system-architecture.md#android)).

**Status:** placeholder (M4 stage A1). Nothing is scaffolded yet; the empty Android project is created in transition phase T6 ([transition plan](../docs/architecture/architecture-transition-2026-12-08.md#12-phased-implementation-plan)).

**Approved 2026-12-07:** application ID and namespace `com.notreallyflash.pebble`; minimum SDK 26 ([changelog](../docs/planning/changelog.md#2026-12-07--m4-decisions-approved-and-stage-a2-local-supabase)).

- Signs in through the FastAPI backend's first-party authentication and sends the opaque session token as a bearer token. The token is stored encrypted with an Android Keystore-backed key and excluded from backups. All application data goes through the backend, through a client generated from the OpenAPI document. (*Superseded 2026-12-08:* Supabase Auth for sign-in.)
- Money (from M5) uses `BigDecimal`, parsed from the API's decimal strings.
- Never commit `local.properties`, signing keys (`*.jks`, `*.keystore`, `keystore.properties`) or `google-services.json`; all are ignored.
