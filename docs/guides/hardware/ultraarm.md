# Drive an ultraArm from a scenario

Move an Elephant Robotics ultraArm P340 from a scenario. A small HTTP bridge owns the serial port and the G-code, and the scenario calls it with `http` steps. The scenario starts and stops the bridge itself. The page covers the bridge and the scenario that moves the arm. It also lists the checks to run on a real arm first.

## Prerequisites

- Bajutsu installed, on a machine with the arm connected over USB.
- For a real arm: Python 3 with `pyserial` (`pip install pyserial`). The emulator needs nothing extra.
- The serial port name your operating system gives the arm.
- Chromium, which the guide's web target launches before the first step. See [quickstart](../../start/quickstart.md#if-chromium-is-not-found).

## What is in the folder

Every path below starts from this page's folder; the files sit in its `ultraarm-bridge/` subfolder.

| File | Role |
|---|---|
| [`ultraarm-bridge/arm_bridge.py`](ultraarm-bridge/arm_bridge.py) | The bridge. It speaks G-code to the arm and HTTP to the scenario. `--fake` emulates the arm. |
| [`ultraarm-bridge/arm.config.yaml`](ultraarm-bridge/arm.config.yaml) | The target the scenarios run on. |
| [`ultraarm-bridge/scenarios/arm-move.yaml`](ultraarm-bridge/scenarios/arm-move.yaml) | Carries the bridge's start and stop as inline scripts. Starts the bridge, homes, moves, waits for idle, checks that the bridge refuses an out-of-range target, and stops the bridge. |

The bridge holds the arm's protocol and workspace limits. The `http` steps run in the runner process and need no capability from the target ([steps-data](../../reference/scenario/steps-data.md)). The same scenario works on any target.

## Run it against the emulator

1. Change to the folder.

   ```bash
   cd docs/guides/hardware/ultraarm-bridge
   ```

2. Run the scenario file. Without `ARM_SERIAL_PORT`, the `beforeScenario` script launches the bridge with `--fake`.

   ```bash
   bajutsu run --config arm.config.yaml --target arm-rig --scenario scenarios/arm-move.yaml
   ```

   The run prints a `beforeScenario` and an `afterScenario` line for each scenario. It ends with `PASS` and the path of the run's `manifest.json`.

## Check a real arm before the first move

Run these once with the bridge started by hand. Keep the arm clear of the phone and the stand.

1. Start the bridge on the arm's port.

   ```bash
   python3 arm_bridge.py --port /dev/cu.usbserial-110
   ```

2. Home the arm and read its status.

   ```bash
   curl -X POST localhost:8790/home
   curl localhost:8790/status
   ```

   `/home` must return 200. `/status` must return `idle` with a pose. A 504 means the arm did not answer in time.

3. Confirm each point the bridge assumes. The code follows the vendor's library, not your firmware.
   - `G0` answers `ok` when the arm queues the line. `M9` answers `Moving end` after the arm stops.
   - Opening the port does not move the arm. The bridge drops the boot banner for three seconds.
   - `M15` halts a queued move. The cleanup rule depends on it.
   - `LIMITS` matches what the arm can reach without hitting the phone or the stand. Tighten it.

## Run the scenario against the arm

Export the port and run the same command. The runner passes the variable to the `beforeScenario` script.

```bash
ARM_SERIAL_PORT=/dev/cu.usbserial-110 \
  bajutsu run --config arm.config.yaml --target arm-rig --scenario scenarios/arm-move.yaml
```

To keep the bridge up between runs, start `arm_bridge.py` once under a service manager. The `beforeScenario` script then exits at once, because `/health` already answers. The `afterScenario` script stops a bridge it launched itself. It reads the process id it wrote under `BAJUTSU_SCRATCH_DIR`. A resident bridge leaves no such file, so the script leaves it running.

A physical arm serves one scenario at a time. Run these scenarios without `--workers`, because each scenario starts and stops the bridge.

## The scenario

The scenario's own `hooks` start the bridge before the scenario and stop it after. A relative path in `cmd` resolves against the scenario file's directory. The runner splits a `cmd` with shell quoting rules and runs it without a shell. `bash -c '...'` passes a multi-line script as one argument. That script cannot hold a single quote. The scenario waits for the end of the move with the `http` wait form. It repeats `GET /status` until `state` is `idle` or `timeout` passes ([steps-data](../../reference/scenario/steps-data.md#http)).

```yaml
hooks:
  beforeScenario:
    - name: armbridge_up
      timeout: 30
      cmd: |
        bash -c '
        set -eu
        port=8790
        curl -fsS "http://127.0.0.1:$port/health" >/dev/null 2>&1 && exit 0
        if [ -n "${ARM_SERIAL_PORT:-}" ]; then link="--port $ARM_SERIAL_PORT"; else link=--fake; fi
        nohup setsid python3 ../arm_bridge.py --http-port "$port" $link \
          >"$BAJUTSU_SCRATCH_DIR/arm-bridge.log" 2>&1 &
        echo $! >"$BAJUTSU_SCRATCH_DIR/arm-bridge.pid"
        for _ in $(seq 1 50); do
          curl -fsS "http://127.0.0.1:$port/health" >/dev/null 2>&1 && exit 0
          sleep 0.2
        done
        echo "the arm bridge did not answer" >&2
        exit 1
        '
  afterScenario:
    - name: armbridge_down
      cmd: |
        bash -c '
        kill "$(cat "$BAJUTSU_SCRATCH_DIR/arm-bridge.pid")" 2>/dev/null || true
        '
steps:
  - http: { method: POST, url: "http://127.0.0.1:8790/home", status: 200, requestTimeout: 60 }
  - http:
      method: POST
      url: http://127.0.0.1:8790/move
      headers: { Content-Type: application/json }
      body: '{"x": 150, "y": 0, "z": 60, "speed": 80}'
      status: 202
  - http:
      method: GET
      url: http://127.0.0.1:8790/status
      timeout: 20
      interval: 0.5
      until: { json: { path: state, equals: idle } }
cleanup:
  - on: always
    steps:
      - http: { method: POST, url: "http://127.0.0.1:8790/stop", status: 200 }
```

## Bridge API

✅ blocks until the arm finishes, ❌ returns once the arm has the command.

| Request | Arm command | Waits | Answers |
|---|---|---|---|
| `GET /health` | none | ❌ | 200 `{"ok": true}` |
| `POST /home` | `G28` | ✅ | 200 after homing |
| `POST /move` with `x`, `y`, `z`, optional `speed` | `G0 X Y Z F` | ❌ | 202 `{"queued": true}` |
| `GET /status` | `M9`, `M114` | ❌ | 200 `{"state": "idle" or "moving", "pose": [x, y, z]}` |
| `POST /stop` | `M15` | ✅ | 200 |

- `x`, `y`, and `z` are millimetres. `speed` is 1 to 200 mm/s and defaults to 50.
- A coordinate outside `LIMITS`, or a malformed body, answers 400 with the reason.
- A silent serial line answers 504.
- The bridge binds to `127.0.0.1` and has no authentication. Keep it on the loopback address.

## The arm's protocol

The bridge sends one carriage-return-terminated line per command at 115200 baud. The lines come from the vendor's `ultraArm` classes.

| Purpose | Line | Reply the bridge reads |
|---|---|---|
| Home | `G28` | `ok` |
| Move | `G0 X<mm> Y<mm> Z<mm> F<mm/s>` | `ok` once the arm has the line |
| Position | `M114` | `COORDS[x,y,z]` |
| Move ended | `M9` | `Moving end` after the arm stops |
| Stop jog | `M15` | `ok` |

`G0` answers when the arm takes the line, not when it stops. The bridge polls `M9`, and the scenario waits on `/status`.

## Behavior to know

- One command talks to the arm at a time. The link takes a lock around each command, so two runs on one bridge never interleave lines.
- The `beforeScenario` script writes the bridge's log and process id under `BAJUTSU_SCRATCH_DIR`. One scenario's `beforeScenario` and `afterScenario` commands share that directory.
- The runner copies each command's log into the run's `hooks/` evidence ([config hooks](../../reference/config-hooks.md#running-a-command)).
- The runner starts each `hooks` command in its own process group and sends output to files. A bridge left running does not hold the run open.
- A `cleanup` rule runs on every path, including a cancelled scenario ([phases](../../reference/scenario/phases.md)).
- The `afterScenario` commands run after `cleanup`. The `/stop` call reaches the bridge before the `afterScenario` script ends it.
- A failing `beforeScenario` command fails the scenario before any step. The `afterScenario` commands still run.

## References

- [`pymycobot`](https://pypi.org/project/pymycobot/): the vendor's Python library, the source of the serial settings and command lines.
- [ultraArm P340](https://robots.ros.org/ultraarm-p340/): the arm.
- [Scenario steps: data](../../reference/scenario/steps-data.md): the `http` step and its wait form.
- [Config hooks](../../reference/config-hooks.md): `beforeRun`, `afterRun`, and how a command runs.
- [Scenario phases](../../reference/scenario/phases.md): the `cleanup` rules.
