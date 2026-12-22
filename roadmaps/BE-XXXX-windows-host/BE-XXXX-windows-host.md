**English** · [日本語](BE-XXXX-windows-host-ja.md)

# BE-XXXX — Run Bajutsu on Windows

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-windows-host.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-XXXX%22) |
| Topic | Platform support |
<!-- /BE-METADATA -->

## Introduction

Bajutsu gains two supported routes on a Windows machine. Windows Subsystem for Linux (WSL2) is
the Linux environment built into Windows. It runs everything that Linux runs. Native Windows runs
`bajutsu run` on web and Android. It refuses the server, the worker, and `hooks` commands.
The refusal names WSL2.
GitHub Actions drives both routes, so each stays working without a Windows machine at hand.

## Motivation

Two of the three platforms Bajutsu drives, web and Android, need no Mac. Teams that test them also
work on Windows. Before this item, every command stopped on Windows at import time. The CLI loaded
`pty` and `curses`, which Python does not ship there. The shared code never needed either module.

Nothing told a Windows user which route to take. The documentation listed web and Android as
available on any operating system. No check ran on Windows, so nobody could tell when that
statement stopped being true.

A reader can check the outcome on the Actions page. The `E2E (windows)` workflow holds a web run
and an Android run on native Windows. It holds the same pair inside WSL2. All four pass.

## Detailed design

### The two routes

| Feature | WSL2 | Native Windows |
|---|---|---|
| `run` on web and Android | Same as Linux | Supported |
| `serve`, `worker` | Same as Linux | Refused with exit code 2 |
| `hooks` commands | Same as Linux | Refused before any device work |
| iOS Simulator | Needs a Mac | Needs a Mac |

The refused features depend on POSIX facilities. The server checks file ownership. The worker and the
`hooks` runner stop a command through its process group. A partial port could start a process
that nothing can stop. Refusing at the start is safer.

### Unit 1: start on native Windows

The XCUITest touch reader imports `pty` where it opens a terminal. The `repl` command imports its
`curses` view on use, and falls back to the line prompt on Windows. Standard output and error switch
to UTF-8. A redirected `bajutsu --help` otherwise ends in an encoding error.

### Unit 2: stop child processes on native Windows

Windows delivers no `SIGINT` to a child process. A screen recording ends when Bajutsu ends
the local `adb` process. The existing interrupt over `adb` finalizes the file on the
device. Bajutsu stops a late posture command with `taskkill`, which ends its whole process
tree. It reads the output of `adb`, Git, and the `claude` CLI as UTF-8, whatever the code page.

### Unit 3: refuse what needs WSL2

One module, `bajutsu/common/native_windows.py`, owns the platform check and the message. `serve` and
`worker` call it before they do anything else. A run calls it before it reserves a device, when a
target or a scenario declares a `hooks` command.

### Unit 4: prove both routes on Actions

One workflow holds three jobs, and one script drives them in Git Bash and in Ubuntu.

| Job | Runs on a pull request | Checks |
|---|---|---|
| `native-web` | When the Python core or the web demo changes | Piped help, web scenarios, the refusal of `serve` |
| `native-android` | When Windows-specific code changes | APK build, emulator boot, two scenarios, a recording |
| `wsl` | When Windows-specific code changes | Web and Android scenarios, the web UI from a Windows client |

Each job also runs nightly and on demand. The workflow is a signal, not a required check. A hosted
Windows runner offers hardware acceleration to an emulator on either route. The prototype runs
confirmed it.

### Unit 5: document the routes

A new page, `docs/start/windows.md`, compares the routes and gives the steps for each. A
`.gitattributes` rule keeps shell scripts on LF line endings. A checkout made by Git for Windows
otherwise breaks them inside WSL2.

### Not covered

A hosted runner is not a desktop. Sleep, a firewall product, a home-edition Windows, and a phone on
USB remain unchecked. A check on a physical machine is a separate follow-up and blocks nothing here.

### Glossary

- **Native Windows**: Bajutsu running on Windows itself, outside WSL2. The entry belongs in
  `docs/reference/glossary-drivers-platforms.md`.

## Alternatives considered

| Alternative | Why not |
|---|---|
| WSL2 only | The least work. It turns away users whose machine policy forbids WSL2, though the fixes for `run` are small. |
| A full native port | `serve`, `worker`, and `hooks` need new process, lock, and ownership code. WSL2 already runs them unchanged. |
| A server elsewhere, with Windows as the browser | It works today and stays available. It needs a second machine, so it does not answer "run it on my PC". |
| A Docker image | It needs WSL2 underneath on Windows. It then adds a layer between the emulator and `/dev/kvm`. |
| The emulator on Windows, Bajutsu in WSL2 | It needs `adb` and port forwarding across the two network stacks. An emulator inside WSL2 needs neither. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — Start on native Windows.
- [x] Unit 2 — Stop child processes on native Windows.
- [x] Unit 3 — Refuse what needs WSL2.
- [x] Unit 4 — Prove both routes on Actions.
- [x] Unit 5 — Document the routes.

Log: 2026-12-22, all five units landed together with this proposal.

## References

- [BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md): the in-process `run` on Windows
- [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md): the operating system a worker reports
- [Issue #3287](https://github.com/bajutsu-e2e/bajutsu/issues/3287): the import error at startup
- [Issue #3288](https://github.com/bajutsu-e2e/bajutsu/issues/3288): the Android recording that could not stop
- [Microsoft: advanced settings in WSL](https://learn.microsoft.com/windows/wsl/wsl-config)
