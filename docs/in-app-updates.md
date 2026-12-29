# In-app updates (candidate)

Windows: click **软件更新** in the left navigation. Android: open **连接 → 软件更新**. Enabled builds check for eligible newer versions when opened, and users can also check manually. If a signed newer release exists, the button shows 有新版. Click 下载并安装, confirm, then complete the normal Windows installer or Android system installation dialog. Android may ask to allow installation from this app once. Never uninstall the old app to update. Preview builds may receive newer previews and stable builds; stable builds never auto-select previews. No purchase or new hosting service is required.

## Release engineering

1. Provision a separate, encrypted P-256 release-signing key in owner-controlled secure storage. On the Windows release computer, `python -m tools.provision_update_key --version 0.7.0-preview.9` creates or reuses a current-user DPAPI-protected key outside the checkout and pins only its public key; it refuses to replace a known missing or mismatched key. An optional `--backup-encrypted <external-path.pem>` exports an encrypted offline backup after choosing a distinct passphrase. It must never enter the Git repository, public assets, shell history, or logs. Protect a backup; production updates cannot be signed with a lost key.
2. Place the corresponding **public** SubjectPublicKeyInfo DER (Base64) in personal_memory/web/update-config.json, set version to the exact candidate release, and bump Android versionName/versionCode consistently. Review public key fingerprint from an independent trusted copy. An empty key disables updates; do not distribute it as a fully enabled updater.
3. Build the normal Windows portable and setup assets, and Android APK signed by the existing production Android signer. Verify APK signing certificate and package ID, versionCode strictly increasing; verify installer bundle version and that both packaged update-config.json files match the version/public key. Do not publish synthetic fixtures.
4. From the repository root, sign a manifest using an external encrypted key (password is entered without echo):

   python -m tools.sign_update_manifest --version 0.7.0-preview.9 --windows Shiyi-Setup.exe --android Shiyi.apk --android-version-code 13 --encrypted-key <private-encrypted-key.pem> --out shiyi-update.json

   Alternatively use `--dpapi-key <external-protected-key.dpapi>` in place of `--encrypted-key` on the same Windows account; no key password or private material is displayed.

5. In the public GitHub repository Icsya05/ai-personal-memory, release tag must be v followed by the exact version, mark preview releases as prereleases. Upload the exact two signed-in-manifest artifacts and shiyi-update.json together, then publish. Do not overwrite an existing release with different package bytes. Verify the public release download with an isolated old version bearing the pinned public key, and upgrade a dedicated Windows/Android fixture. Keep previous install and data intact.
6. Update the guide and publication history, verify native app prompts. The new installer installs a stable MemoryMCP.exe launcher in the Shiyi Programs folder; new AI grants use this stable path. Existing MCP clients referencing versioned executables need a one-time path change with their existing authorization unchanged. Once migrated the launcher follows each later installed version automatically. Portable use remains version-local. Old clients without updater need one initial installation of an enabled signed release.

Discovery only uses the public GitHub Releases API and downloads from the exact repository or the allowed official GitHub asset CDN. The signing key, not the listing, authenticates the version, exact package artifact, file size and SHA-256. Android additionally checks package identity, versionCode, versionName and matching installed APK certificate; the OS controls installation. No account details are sent. Source candidate has no production trust key, no real release yet, and does not replace the installed app.

References: https://docs.github.com/en/rest/releases/releases and https://docs.github.com/en/rest/releases/assets
