# web

Next.js and TypeScript Web companion ([system architecture](../docs/architecture/system-architecture.md#web)). Its scope is limited to [PRD section 14](../docs/product/product-requirements.md#14-client-platform-scope-mvp); feature parity with Android is not a goal.

**Status:** placeholder (M4 stage A1). The empty Next.js project is created in M4 stage A6; nothing is scaffolded yet.

- Uses Supabase Auth for sign-in and session handling only; all application data goes through the FastAPI backend.
- Only public values (the Supabase URL, the public anon key, the API base URL) may reach the browser bundle. No service-role key or other secret belongs in this project.
- Environment templates will be committed as `.env.example`; real `.env` and `.env.*` files are ignored.
