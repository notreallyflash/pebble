# web

Vite, React and TypeScript Web companion ([system architecture](../docs/architecture/system-architecture.md#web)). Its scope is limited to [PRD section 14](../docs/product/product-requirements.md#14-client-platform-scope-mvp); feature parity with Android is not a goal.

**Status:** placeholder (M4 stage A1). Nothing is scaffolded yet. The framework changed from Next.js to **Vite + React** on 2026-12-08 ([transition record](../docs/architecture/architecture-transition-2026-12-08.md)); the empty project is created in transition phase T6.

- A static single-page app. Sign-in, sessions and all application data go through the FastAPI backend. The session lives in a secure `HttpOnly` cookie set by the backend, with CSRF protection; the app never reads or stores the session token (no `localStorage`).
- Only public values (such as the API base URL) may reach the browser bundle. No secret belongs in this project.
- *Superseded 2026-12-08:* Next.js, and Supabase Auth for sign-in.
- Environment templates will be committed as `.env.example`; real `.env` and `.env.*` files are ignored.
