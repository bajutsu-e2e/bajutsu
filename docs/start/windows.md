# Getting started on Windows

This tutorial takes you from a fresh Windows machine to a first `PASS` and its report. Pick one of
two routes:

- **Native Windows** is the shorter one. It runs `bajutsu run` on web and Android.
- **Windows Subsystem for Linux (WSL2)** is the Linux environment built into Windows. It runs everything
  Linux runs, including the web UI, the worker, and `hooks` commands.

## Choose a route

✅ = works, ❌ = refused with a message that names WSL2.

| Feature | Native Windows | WSL2 |
|---|---|---|
| `bajutsu run` on web | ✅ | ✅ |
| `bajutsu run` on Android | ✅ | ✅ |
| `bajutsu doctor` | ✅ | ✅ |
| `bajutsu serve`, the web UI | ❌ | ✅ |
| `bajutsu worker` | ❌ | ✅ |
| Commands under [`hooks`](../reference/config-hooks.md) | ❌ | ✅ |

The iOS Simulator needs a Mac on either route
([platform support](../reference/platform-support.md)).

## Set up with one command

[`setup_windows.ps1`](../../scripts/setup_windows.ps1) does every setup step of a route and runs the
web demo. It skips what is already there, so you can run it again. It does not set up Android. Run
it in PowerShell.

- For native Windows, it clones into `bajutsu` in your home folder.

    ```powershell
    irm https://raw.githubusercontent.com/bajutsu-e2e/bajutsu/main/scripts/setup_windows.ps1 | iex
    ```

- For WSL2, it installs Ubuntu and asks you to create an Ubuntu user. If Windows needs a
  restart, run the same command again after it.

    ```powershell
    & ([scriptblock]::Create((irm https://raw.githubusercontent.com/bajutsu-e2e/bajutsu/main/scripts/setup_windows.ps1))) -Route wsl
    ```

The demo run ends with a `PASS` line. Then the report opens on native Windows. On WSL2 the folder of
reports opens, and the newest folder in it holds `report.html`. Continue as follows.

- On native Windows, open PowerShell in the `bajutsu` folder. Continue from the third step of route
  A, which serves the demo app again.
- On WSL2, open Ubuntu, then continue with [your first scenario](first-scenario.md).

The two routes below give the same steps by hand.

## Route A: native Windows

Run every command in PowerShell.

1. Install [Git](https://git-scm.com) and [uv](https://docs.astral.sh/uv/), then open a new
   PowerShell window. uv installs Python on demand.

    ```powershell
    winget install --id Git.Git -e
    winget install --id astral-sh.uv -e
    ```

2. Clone the repository and install the web backend with its browser.

    ```powershell
    git clone https://github.com/bajutsu-e2e/bajutsu
    cd bajutsu
    uv sync --extra web
    uv run playwright install chromium
    ```

3. Serve the demo app. Leave this window open.

    ```powershell
    uv run python -m http.server 8787 --bind 127.0.0.1 --directory demos/web/app
    ```

4. Open a second PowerShell window in the `bajutsu` folder and run one scenario.

    ```powershell
    uv run bajutsu run --target web --backend web --config demos/web/demo.config.yaml --no-network --scenario demos/web/scenarios/smoke.yaml
    ```

    You can ignore a line about `cooperative cancellation`. The last line reads as follows.

    ```text
    PASS  C:\path\to\bajutsu\runs\20261222-060214\manifest.json
    ```

5. Open the report in your browser, using the run id printed above.

    ```powershell
    start runs\<run-id>\report.html
    ```

6. Continue with [your first scenario](first-scenario.md). Keep the server of step 3 running in
   place of its first step. In PowerShell, write each command on one line, without the trailing `\`.

The `make` recipes on other pages need WSL2. On this route,
[`bajutsu repl`](../../bajutsu/repl/cli.py) reads one line at a time and does not open its
full-screen view.

## Route B: WSL2

1. Install Ubuntu from PowerShell. Restart Windows if it asks, then open Ubuntu from the Start menu
   and create a user.

    ```powershell
    wsl --install Ubuntu-24.04
    ```

2. In the Ubuntu window, install the tools, then open a new Ubuntu window.

    ```bash
    sudo apt-get update && sudo apt-get install -y make git curl unzip
    curl -LsSf https://astral.sh/uv/install.sh | sh
    ```

3. Clone the repository into the Linux home directory, not under `/mnt/c`. The Windows drive is
   slower and drops Linux file permissions.

    ```bash
    cd ~ && git clone https://github.com/bajutsu-e2e/bajutsu && cd bajutsu
    ```

4. Install the web backend, and Chromium with the libraries it needs on Linux.

    ```bash
    uv sync --extra web
    uv run playwright install --with-deps chromium
    ```

5. Run the demo. The last line starts with `PASS`.

    ```bash
    make -C demos/web e2e
    ```

6. Open the folder of reports in Windows Explorer, then open `report.html` in the newest folder.

    ```bash
    explorer.exe runs
    ```

7. Start the [web UI](../guides/web-ui.md), then open `http://localhost:8765` in a Windows browser.

    ```bash
    make serve ARGS="--config demos/web/demo.config.yaml"
    ```

8. Continue with [your first scenario](first-scenario.md). Its commands work as written.

## Add Android

Finish either route first, then follow [Android emulator](android.md) with these differences.

| Step | Native Windows | WSL2 |
|---|---|---|
| Android SDK, JDK 17, emulator | Install them on Windows | Install them inside Ubuntu |
| Build the showcase app | In `demos/showcase/android`, run `.\gradlew.bat :compose:assembleA11yDebug` | As written |
| Emulator acceleration | Windows Hypervisor Platform | `/dev/kvm`, present when nested virtualization is on |
| Run one scenario | The PowerShell command below | As written |

On native Windows, run the scenario from the repository root.

```powershell
uv run bajutsu run --scenario demos/showcase/scenarios/smoke.yaml --target showcase-compose --udid booted --backend android --config demos/showcase/showcase.config.yaml
```

### The build command

A target's `subject.build` also runs on native Windows. Bajutsu splits the command into words as on Linux and macOS, but keeps every backslash. Quote a word that contains a space.

- Bajutsu looks up a program written with `\` or `/` from the config's directory. Write its extension, as in `.\gradlew.bat`.
- A bare name such as `gradle` also finds a `.bat` or `.cmd` file on `PATH`.

A build is one program and its arguments, not a shell line. Put a sequence of commands into a script. Windows runs a `.bat` or `.cmd` file through `cmd`. Some characters in an argument keep their `cmd` meaning there, even inside quotes. Examples are `&`, `|`, and `%`. Put such an argument into the script itself. In YAML, single quotes keep a backslash unchanged: `build: '.\gradlew.bat assembleDebug'`.

## When something goes wrong

| Symptom | Fix |
|---|---|
| `needs Linux or macOS; on Windows, run it inside WSL2` | The feature needs route B. |
| `uv` or `git` is not recognized | Open a new window, so that it reads the updated `PATH`. |
| `ls /dev/kvm` finds nothing in WSL2 | Turn on virtualization in the firmware settings. Keep `nestedVirtualization` on in `.wslconfig`. |
| A canceled native run leaves no report | Expected on native Windows ([`cancellation.py`](../../bajutsu/common/cancellation.py)). |
| `device operation timed out` on the first Android run | A new emulator is still busy after its first boot. Run the command again a few minutes later. |
