<p align="center">
  <img src="assets/icons/logo.png" alt="Bajutsu logo" width="200" height="200">
</p>

# Bajutsu

Bajutsu (馬術) is a natural-language-driven end-to-end testing tool. A scenario is a YAML file.
It drives one backend-agnostic driver interface on iOS, Android, and the web. AI helps you author
scenarios and investigate problems. A deterministic runner alone decides `pass` or `fail`.

```yaml
scenarios:
  - name: sign in and count one tap
    steps:
      - tap: { id: onboarding.start }
      - type: { text: "a@b.com", into: { id: auth.email } }
      - type: { text: "pw", into: { id: auth.password } }
      - tap: { id: auth.submit }
      - wait: { for: { id: home.title }, timeout: 5 }
      - tap: { id: counter.increment }
    expect:
      - value: { sel: { id: counter.value }, equals: "1" }
```

## Try it

Install [git](https://git-scm.com) and [uv](https://docs.astral.sh/uv/) first. This runs the
web demo through Playwright on any OS.

```bash
git clone https://github.com/bajutsu-e2e/bajutsu && cd bajutsu
uv sync --extra web
make -C demos/web e2e
```

A passing run ends with `PASS  <path>/runs/<run-id>/manifest.json`. The report is `report.html`
beside it.

## Where to go next

| I want to... | Start here |
|---|---|
| Use the tool | [docs/start/quickstart.md](docs/start/quickstart.md) |
| Understand the internals | [docs/internals/architecture.md](docs/internals/architecture.md) |
| Contribute | [CONTRIBUTING.md](CONTRIBUTING.md) |

## Supported platforms

| Platform | Backend | Needs |
|---|---|---|
| iOS Simulator | XCUITest | macOS with Xcode |
| Android | adb | Android toolchain and an emulator |
| Web | Playwright | Chromium, on any OS |

## License

Apache-2.0. See [LICENSE](LICENSE).
