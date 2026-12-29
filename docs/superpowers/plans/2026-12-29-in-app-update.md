# In-app Update Implementation Plan

> Native execution, staged with targeted tests and security review before actual publication.

**Goal:** Desktop and Android show a newer eligible version and download/install it without requiring the user to navigate GitHub manually.

**Architecture:** Public GitHub Releases provides unsigned discovery only; a separately trusted P-256 ECDSA signed manifest binds the release version, platform, exact asset name, bytes and SHA-256 digest. Native code verifies the manifest and downloads only trusted HTTPS GitHub release assets; the UI receives only a summary and requests installation by version, never arbitrary URLs. Windows launches the verified installer only after explicit user action; Android verifies package and signing certificate then invokes the OS-controlled installation screen.

**Tech stack:** Python cryptography / urllib, Android Java JCA / HTTPSURLConnection, shared web UI.

## Constraints and review
- Existing free setup, no paid services. Existing versioned install directories and user data untouched; do not delete earlier versions, reset account, or replace APK with a different signing key.
- Pinned production public key is injected/committed only after secure release-key provision and review. Development fixtures use ephemeral keys; absent key means updater unavailable, not trust bypass.
- Preview installations can see newer previews and stable releases; stable ignores previews. Version and Android versionCode must strictly increase. Never execute untrusted text or auto-install unattended.
- Only exact repo, tag, safe filename; HTTPS-only bounded redirects to explicitly allowed GitHub CDN hosts. No tokens, cookies, or third-party request paths. Incoming manifest max 32 KiB, metadata max 1 MiB, packages max 512 MiB.
- Download to unique temporary app-owned file; verify exact bytes and SHA256, delete only failed temporary download, avoid reusing user-editable cache. Android same package and signing certificate; OS confirmation. Windows explicit confirmation and existing per-user Setup.exe. Actual installation tested with a safe fixture first.
- Release signing key kept outside repo, separate from Android signing key. Release script emits manifest from final assets; no plaintext private key in logs or fixture.
- Rollout review: tampered manifest/asset, unknown redirect, downgrade, stable channel, wrong Android signer/package, interruption, duplicate clicks, user data persistence.

## Steps
1. Add manifest spec, Python verifier and signing CLI, test correct, tampered, downgrade, invalid filename/length, malformed and channel. Use cryptography ECDSA DER and Base64 envelopes.
2. Add bounded GitHub discovery/native downloader and Windows owner-authenticated workspace routes. Test with synthetic release metadata/files and refused redirects; run isolated UI entry point. No actual installer execution until user-approved release.
3. Implement Android equivalent native verifier/downloader and package/signer validation, user-initiated Android installer, private content provider; separate executor so sync is not blocked. Verify fixture compilation and Java tests.
4. Shared UI version/check/download status, explicit install button and clear instructions if system permission needed; no production key or real install yet.
5. Final integration check with signed release artifacts and actual current devices; document publishing command, stable MCP path compatibility, add app update user guide.
