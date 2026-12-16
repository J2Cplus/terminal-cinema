# V6.5.2 — Cinema Arcade experimental prerelease

Manual opt-in test. V6.5.1 stays the stable release.

- Games menu includes 2048, Tic-tac-toe and online WebView launcher.
- Standalone installer bundles the verified companion APK and offers Android installation approval. Retry with YouTube --install-arcade.
- Configure your own HTTPS URL with YouTube --arcade-url 'https://example.org/' and select Games > Web games. The companion asks before connecting and retains the configured URL locally.
- Native Android WebView, no separate Chrome window required. HTTPS-only navigation limited to the selected host, normal TLS and Safe Browsing, no local file access, JavaScript bridges, or camera/microphone permissions. Cross-origin navigation and third-party cookies may not work.
- APK is signed with an ephemeral test certificate, not an independent production signing key. Future previews may require uninstalling the companion first, which clears its app data. Android installation permission and managed-device restrictions still apply.

APK compilation/signature checks and terminal regression/installer validation are gated before publication. Device installation, WebView compatibility with specific websites, and physical display/audio testing are unverified. No site is bundled or represented as trusted or affiliated. The prior stable release is not replaced.
