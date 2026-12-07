# android

Kotlin and Jetpack Compose Android app: the primary, full-featured client ([system architecture](../docs/architecture/system-architecture.md#android)).

**Status:** placeholder (M4 stage A1). The empty Android project is created in M4 stage A5; nothing is scaffolded yet. The application ID, namespace and minimum SDK are open decisions.

- Uses Supabase Auth for sign-in and session handling only; all application data goes through the FastAPI backend, through a client generated from the OpenAPI document.
- Money (from M5) uses `BigDecimal`, parsed from the API's decimal strings.
- Never commit `local.properties`, signing keys (`*.jks`, `*.keystore`, `keystore.properties`) or `google-services.json`; all are ignored.
