# Windows

This page sets Bajutsu up on a Windows machine. Windows Subsystem for Linux (WSL2) is the Linux
environment built into Windows. It runs every feature that Linux runs. Native Windows runs `bajutsu run` on web and Android without WSL2. The
iOS Simulator needs a Mac on either route ([platform support](../reference/platform-support.md)).

## Choose a route

✅ = works, ❌ = refused with a message that names WSL2.

| Feature | WSL2 | Native Windows |
|---|---|---|
| `bajutsu run` on web | ✅ | ✅ |
| `bajutsu run` on Android | ✅ | ✅ |
| `bajutsu serve` | ✅ | ❌ |
| `bajutsu worker` | ✅ | ❌ |
| Commands under [`hooks`](../reference/config-hooks.md) | ✅ | ❌ |

On native Windows, [`bajutsu repl`](../../bajutsu/repl/cli.py) reads one line at a time.
It does not open its full-screen view.

## Set up WSL2

1. Install Ubuntu from PowerShell, then restart if Windows asks for it.

    ```powershell
    wsl --install Ubuntu-24.04
    ```

2. In the Ubuntu shell, install `make`, Git, and [uv](https://docs.astral.sh/uv/).

    ```bash
    sudo apt-get update && sudo apt-get install -y make git curl unzip
    curl -LsSf https://astral.sh/uv/install.sh | sh
    ```

3. Clone the repository inside the Linux home directory, not under `/mnt/c`. The Windows drive is
   slower and drops Linux file permissions.

    ```bash
    cd ~ && git clone https://github.com/bajutsu-e2e/bajutsu && cd bajutsu
    ```

4. Follow the [quickstart](quickstart.md) from its install step. Chromium needs extra libraries on
   Linux. Install them before the demo step.

    ```bash
    uv run playwright install --with-deps chromium
    ```

5. For Android, install the Android SDK and its emulator inside Ubuntu, then follow
   [Android emulator](android.md). The emulator needs `/dev/kvm`.
   WSL2 provides it when nested virtualization is on.

    ```bash
    ls /dev/kvm
    ```

6. For the web UI, run `make serve` in Ubuntu, then open the address it prints in a Windows browser.

## Set up native Windows

1. Install [git](https://git-scm.com) and [uv](https://docs.astral.sh/uv/), then clone the repository
   from PowerShell.

    ```powershell
    git clone https://github.com/bajutsu-e2e/bajutsu
    cd bajutsu
    uv sync --extra web
    uv run playwright install chromium
    ```

2. Serve the demo app in one terminal. The `make` recipes of the other pages need WSL2.

    ```powershell
    uv run python -m http.server 8787 --bind 127.0.0.1 --directory demos/web/app
    ```

3. Run the demo scenario in a second terminal. The last line starts with `PASS`.

    ```powershell
    uv run bajutsu run --scenario demos/web/scenarios/smoke.yaml --target web --backend web --config demos/web/demo.config.yaml
    ```

4. For Android, install a JDK 17 and the Android SDK, and put `adb` on `PATH`. Build the app with
   `gradlew.bat`, start an emulator, then use the `run` command of [Android emulator](android.md).

    ```powershell
    cd demos/showcase/android
    .\gradlew.bat :compose:assembleA11yDebug
    ```

## When something goes wrong

| Symptom | Cause and fix |
|---|---|
| `needs Linux or macOS; on Windows, run it inside WSL2` | The feature needs WSL2. Set it up as above. |
| `ls /dev/kvm` finds nothing in WSL2 | Nested virtualization is off. Turn on virtualization in the firmware settings, and keep `nestedVirtualization` on in `.wslconfig`. |
| `cooperative cancellation is unavailable` on native Windows | Expected. A canceled run writes no report there ([`cancellation.py`](../../bajutsu/common/cancellation.py)). |
