# Private ChatGPT Sites integration

The shipped ordinary V2 path supports all eligible current and future personal memories, independently revocable read/write scope and automatic token renewal. Preview.10 adds structured long tasks and reference archives as independent encrypted domains. This source is not proof of a current hosted deployment. A Site must remain owner-private, using only its owner's pairing code; never reuse another person's Site, grant, or key. Existing ordinary sync does not depend on these tools.

The signed-in owner confirms ordinary scope and, if enabled, separate task/reference scopes in Shiyi, then enters a one-use pairing code in their private Site. A connected device refreshes authorized projections after verified sync. Native whole-vault encryption keys never enter the Site. Pending writes are queued until native commit and exact receipt; natural ChatGPT invocation depends on the model and platform. Ordinary `kind=task` is not a structured long task; reference notes are not personal facts. The owner can revoke any scope. Previously paired ordinary-only links are not silently expanded. Never enter a login password or sync phrase in a Site.

## Source and migration dependency order

- `sql-candidate/private_pairing_hardened_candidate.sql` and `account_wide_projection_v2.sql`: baseline private pairing and ordinary V2. **Do not repeat existing live migrations or reapply the legacy standalone feature flag** (`site_feature_flag_candidate.sql`). Check actual function definitions, privileges, Vault and capacity baseline before applying anything.
- On a matching already deployed V2 baseline, review and apply the following in order: [reference snapshots](../../supabase/references.sql), `sql-candidate/structured_task_v1.sql`, `sql-candidate/structured_reference_v1.sql`, `sql-candidate/whole_library_pairing_v1.sql`, then [shared logical storage budget v2](../../supabase/shared-storage-budget-v2-candidate.sql). These are migration candidate source files; do not activate the new hosted Worker until the relevant RPCs and roles are confirmed. Do not drop user data to roll back a deployment.
- `site-template/worker/index.js`: portable owner-private Site handler supporting ordinary, task and reference tools. D1 refresh capability is encrypted per actor/instance. Require actual platform-authenticated identity, not user-supplied headers at a public reverse proxy.
- `site-template/drizzle/0000_private_site_links.sql`: D1 migration, applied by the hosting build workflow.
- `personal_memory/web/cloud.js`: shared owner UI for scope preview, one-time pairing, separate revoke, native encrypted sync and exact read-back. Use matching signed Windows and Android builds.

## Private Site creation (after the matching backend and client are deployed)

Use the official Plugin Creator/ChatGPT Sites workflow (https://help.openai.com/en/articles/20001547-hosting-a-plugin-with-chatgpt-sites). Use the sanitized source in this directory. Keep the Site private to its owner; publish with MCP capability and D1 binding. Do not copy another person's private Site, runtime secrets or database. Supported personal plan requirements: https://help.openai.com/en/articles/20001339-creating-and-using-chatgpt-sites. Personal Sites plugins are not directly shareable to other personal accounts; every user creates and connects their own. Free/Go not supported by this Sites route.

For a shared free project, apply the reviewed [v2 logical storage budget](../../supabase/shared-storage-budget-v2-candidate.sql) after every additional domain migration. It is a logical encrypted-payload guard, not a promise about physical database size. Set the following in that Site's protected environment configuration, never in source or chat:

- `SHIYI_BACKEND_URL`: the trusted HTTPS Shiyi backend project origin, e.g. a matching configured Supabase origin.
- `SHIYI_PUBLISHABLE_KEY`: its public publishable key (not a service role key).
- `SHIYI_SITE_KEY`: a unique random 32-byte (64 hexadecimal character) Site-local secret, never reused between Sites. Generate and store through the Site owner's protected setup, not in chat or committed files.

Build manifest must retain the Site's platform-generated `project_id`, declare `"capabilities":["mcp"],"d1":"DB"`, and copy Worker, manifest and ordered D1 migrations into deployable output. The template includes a dependency-free build command `node scripts/build.mjs` after the hosting helper assigns the project ID; it copies only public source, manifest and D1 migration. Use the current Sites hosting helper to save/publish privately, and set runtime secrets separately. Local support for Plugin Creator or account UI can vary and should be verified. Site hosting and plan availability may change.

## Verification before public user instructions

Local app tests include `tests/private_site_projection.mjs`, `tests/private_site_ui.cjs`, existing `tests/cloud.cjs`, existing `tests/account_boundary.cjs`. All passed in an isolated test (Windows/Android layout with fictional records and synthetic network, no real data). Site and database e2e synthetic tests additionally covered two independent users, explicit scope, claim replay, encrypted capability, stale revision, update, deletion and revoke. The ordinary V2 path was previously verified with a hosted owner-private connection; the newly structured task/reference paths require real hosted deployment and device verification. Synthetic tests alone do not establish every client or plan. No paid service or public directory review is assumed.

## Database key and rollout

Before applying the hardened SQL, verify pgcrypto is installed in the expected schema and the server is patched. Provision a fresh 64-hex-character random secret named `shiyi_remote_projection_v1` via the protected administrator Vault workflow. Do not embed it in SQL source, shell history, logs, Site config or ChatGPT. Verify the Vault view and helper functions are inaccessible to anon/authenticated; review rotation and backup before accepting actual projections. The unencrypted early prototype is not a deployable migration.
