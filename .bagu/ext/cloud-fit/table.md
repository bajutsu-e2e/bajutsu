| Edits under `bajutsu/run/xcuitest/`, `bajutsu/run/xcuitest_live/`, `BajutsuKit/`, or `demos/showcase` iOS code, or asks to run on a Simulator or device | Local (needs macOS, Xcode, `simlock`) |
| Asks for Android emulator or `adb` runs against a device | Local (a cloud VM rarely has KVM). Pure `adb` parser or driver logic with fake backends is fine |
| Asks to look at the `make serve` UI in a browser, take screenshots, or tune layout by eye | Local |
| Needs `ANTHROPIC_API_KEY` for `record`, `crawl`, or `triage --ai` | Cloud only once the user adds it to the cloud environment; otherwise local |
| Python core under `bajutsu/` (except the paths above), `bajutsu/run/playwright/`, `bajutsu/run/fake/`, tests, `scripts/` | Cloud (`make lint-tools` installs gitleaks and actionlint there) |
| `docs/`, `roadmaps/`, `README.md`, `AGENTS.md`, `.apm/skills/`, `.bagu/`, `.github/` | Cloud |
