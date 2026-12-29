# Private ChatGPT Sites integration (development candidate)

This directory is a **candidate**, not an enabled cloud release. Keep the Site owner-private, do not point at a real account until the SQL/API and security boundary have been reviewed, and do not use sensitive records. Existing normal memory sync and its end-to-end encryption do not depend on this feature.

The intended flow: each eligible ChatGPT user creates their own private Site with the included read-only MCP server, obtains a Site instance ID, and selects/share-previews records inside the signed-in Shiyi app. A one-use pairing code is pasted into that private Site's pairing UI. The Site stores only its encrypted revocable capability; the common backend stores explicitly consented, bounded record projections independent of the encrypted whole native vault. A record update/deletion is refreshed after verified account sync; stale cloud revision fails closed. Both the Site capability and server-side selected projection are encrypted at rest; approved content is readable to the authorized service on demand. User revokes in Shiyi at any time. Never enter a Shiyi login password or sync phrase in a Site.

## Candidate files

- `sql-candidate/private_pairing_hardened_candidate.sql`: tested on isolated PostgreSQL WASM using synthetic auth claims; encrypts the selected projection with AES-256 PGP integrity protection and a separate Supabase Vault secret; requires secure key provisioning/rotation, a patched pgcrypto build, review of real deployment privileges and actual auth behavior. The candidate includes 60 successful recall calls per grant per minute, with a sanitized 429. Invalid cap attempts do not allocate grant rows. It reads only ordinary vault revision, not ciphertext.
- `sql-candidate/site_feature_flag_candidate.sql`: legacy standalone feature flag only. **Do not apply this file to the combined capacity-16 release.** Its ordinary-read definition has been superseded by `supabase/capacity16-candidate.sql`, which reports Site availability dynamically, excludes OAuth clients, and preserves the legacy 4 MiB safety boundary. Apply the reviewed hardened pairing schema before the combined capacity migration.
- `site-template/worker/index.js`: portable private Site handler. D1 capability storage encrypted per actor/instance; MCP tool is read-only. Use platform-generated Site-scoped identity, require actual owner-only Site audience, do not accept user-supplied identity headers at an untrusted public reverse proxy.
- `site-template/drizzle/0000_private_site_links.sql`: D1 schema migration applied by Sites build workflow, not a request handler.
- Shared app owner UI in `personal_memory/web/cloud.js`: explicit record selection, preview, separate consent, pairing code, connected Sites, revoke, and automatic projection refresh after verified ordinary sync.

## Private Site creation (after release)

Use the official Plugin Creator/ChatGPT Sites workflow (https://help.openai.com/en/articles/20001547-hosting-a-plugin-with-chatgpt-sites). Use the sanitized source in this directory. Keep the Site private to its owner; publish with MCP capability and D1 binding. Do not copy another person's private Site, runtime secrets or database. Supported personal plan requirements: https://help.openai.com/en/articles/20001339-creating-and-using-chatgpt-sites. Personal Sites plugins are not directly shareable to other personal accounts; every user creates and connects their own. Free/Go not supported by this Sites route.

If the backend will host many accounts, also review the optional shared logical storage budget in supabase/shared-storage-budget-candidate.md before public registration. Set the following in that Site's protected environment configuration, never in source or chat:

- `SHIYI_BACKEND_URL`: the trusted HTTPS Shiyi backend project origin, e.g. a matching configured Supabase origin.
- `SHIYI_PUBLISHABLE_KEY`: its public publishable key (not a service role key).
- `SHIYI_SITE_KEY`: a unique random 32-byte (64 hexadecimal character) Site-local secret, never reused between Sites. Generate and store through the Site owner's protected setup, not in chat or committed files.

Build manifest must retain the Site's platform-generated `project_id`, declare `"capabilities":["mcp"],"d1":"DB"`, and copy Worker, manifest and ordered D1 migrations into deployable output. The template includes a dependency-free build command `node scripts/build.mjs` after the hosting helper assigns the project ID; it copies only public source, manifest and D1 migration. Use the current Sites hosting helper to save/publish privately, and set runtime secrets separately. Local support for Plugin Creator or account UI can vary and should be verified. Site hosting and plan availability may change.

## Verification before public user instructions

Local app tests include `tests/private_site_projection.mjs`, `tests/private_site_ui.cjs`, existing `tests/cloud.cjs`, existing `tests/account_boundary.cjs`. All passed in an isolated test (Windows/Android layout with fictional records and synthetic network, no real data). Site and database e2e synthetic tests additionally covered two independent users, explicit scope, claim replay, encrypted capability, stale revision, update, deletion and revoke. These do not establish hosted Site behavior; real test identities, platform permission, actual web/mobile tool discovery/call and revocation are required before release. No paid service or public directory review is assumed.

## Database key and rollout

Before applying the hardened SQL, verify pgcrypto is installed in the expected schema and the server is patched. Provision a fresh 64-hex-character random secret named `shiyi_remote_projection_v1` via the protected administrator Vault workflow. Do not embed it in SQL source, shell history, logs, Site config or ChatGPT. Verify the Vault view and helper functions are inaccessible to anon/authenticated; review rotation and backup before accepting actual projections. The unencrypted early prototype is not a deployable migration.
