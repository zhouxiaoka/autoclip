# Code Signing Policy

Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org).

## Scope

This policy applies to all officially published Windows installers and executable artifacts of **AutoClip Desktop** released through the [zhouxiaoka/autoclip](https://github.com/zhouxiaoka/autoclip) GitHub repository.

## Team Roles

| Role | Members |
| --- | --- |
| **Committers** | `@zhouxiaoka` (Project Maintainer) |
| **Reviewers** | `@zhouxiaoka` (Project Maintainer) |
| **Approvers** | `@zhouxiaoka` (Project Maintainer) |

All release artifacts are built reproducibly on GitHub Actions ([`.github/workflows/desktop-build.yml`](.github/workflows/desktop-build.yml)) from annotated release tags in `zhouxiaoka/autoclip` and verified with `build-provenance.json` SHA-256 hashes before release approval.

## Privacy Policy

AutoClip is a local-first desktop application. It does not upload your media files, subtitles, or API keys to AutoClip servers unless you explicitly opt in or initiate an action that requires a third-party service.

Specifically:
- **Local media processing**: Video cutting, reframing, caption burning, and rendering run locally on the user's machine; source videos are never uploaded to any AutoClip server by default.
- **User-configured AI providers**: Model API keys are stored locally on the device and sent only to the model provider endpoint explicitly configured by the user (or run completely offline with Ollama / LM Studio).
- **Strict opt-in failure diagnostics**: Failure diagnostic logs and redacted video clips (up to 60 seconds) are **disabled by default** (`off`) and are only uploaded after the user explicitly checks the consent options; uploaded diagnostics are automatically deleted after 14 days and are never used to train models.
- **Anonymous analytics & crash reporting**: Anonymous usage analytics (PostHog) and optional crash reports (Sentry, when configured at build time; `send_default_pii` disabled, no video/subtitles/keys) are documented in [Privacy Policy](docs/PRIVACY.en.md) and can be disabled individually at any time in **Settings → App**.
- **No third-party font CDN requests**: The desktop UI uses local and system fonts and makes no external requests to Google Fonts or other third-party font hosts on startup.

## Verification & Support

For SHA-256 verification steps and unsigned-build guidance on other platforms, see [CODE_SIGNING.md](docs/CODE_SIGNING.md). Security and signing inquiries can be directed to [GitHub Issues](https://github.com/zhouxiaoka/autoclip/issues) or `christine_zhouye@163.com`.
