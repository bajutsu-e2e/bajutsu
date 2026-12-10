# Drive an ultraArm from a scenario

Move an Elephant Robotics ultraArm P340 from a scenario. A small HTTP bridge drives the arm through the vendor's SDK. The scenario calls the bridge with `http` steps. The scenario starts and stops the bridge itself. The page covers the bridge and the scenario that moves the arm. It also lists the checks to run on a real arm first.

## Prerequisites

- Bajutsu installed, on a machine with the arm connected over USB.
- For a real arm: Python 3 with the vendor's SDK (`pip install pymycobot`). The emulator needs neither the SDK nor an arm.
- The serial port name your operating system gives the arm.
- Chromium, which the guide's web target launches before the first step. See [quickstart](../../start/quickstart.md#if-chromium-is-not-found).

## What is in the folder

Every path below starts from this page's folder; the files sit in its `ultraarm-bridge/` subfolder.

| File | Role |
|---|---|
| [`ultraarm-bridge/arm_bridge.py`](ultraarm-bridge/arm_bridge.py) | The bridge. It calls the vendor's SDK and answers the scenario over HTTP. `--fake` emulates the arm. |
| [`ultraarm-bridge/arm.config.yaml`](ultraarm-bridge/arm.config.yaml) | The target the scenarios run on. |
| [`ultraarm-bridge/scenarios/arm-move.yaml`](ultraarm-bridge/scenarios/arm-move.yaml) | Carries the bridge's start and stop as inline scripts. Starts the bridge, homes, moves, waits for idle, checks that the bridge refuses an out-of-range target, and stops the bridge. |

The bridge holds the arm's SDK calls and workspace limits. The `http` steps run in the runner process and need no capability from the target ([steps-data](../../reference/scenario/steps-data.md)). The same scenario works on any target.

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

3. Confirm each point the bridge assumes about your arm.
   - Opening the port does not move the arm.
   - `/status` reports `moving` right after a `/move` and `idle` once the arm stops.
   - `/stop` halts a queued move. The cleanup rule depends on it.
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

| Request | SDK call | Waits | Answers |
|---|---|---|---|
| `GET /health` | none | ❌ | 200 `{"ok": true}` |
| `POST /home` | `go_zero` | ✅ | 200 after homing |
| `POST /move` with `x`, `y`, `z`, optional `speed` | `set_coords` | ❌ | 202 `{"queued": true}` |
| `GET /status` | `is_moving_end`, `get_coords_info` | ❌ | 200 `{"state": "idle" or "moving", "pose": [x, y, z]}` |
| `POST /stop` | `M15` written to the SDK's port | ❌ | 200 once the line is written |

- `x`, `y`, and `z` are millimetres. `speed` is 1 to 200 mm/s and defaults to 50.
- A coordinate outside `LIMITS`, or a malformed body, answers 400 with the reason.
- A silent arm, or a port that refuses a write, answers 504.
- The bridge binds to `127.0.0.1` and has no authentication. Keep it on the loopback address.

## The SDK calls

The bridge calls the vendor's `ultraArmP340` class in `pymycobot`. The SDK talks to the arm over USB serial.

| Purpose | SDK call | Result the bridge reads |
|---|---|---|
| Home | `go_zero()` | Returns once the arm reports it is home. |
| Move | `set_coords([x, y, z], speed)` | Returns once the arm has the command. |
| Position | `get_coords_info()` | A list of coordinates, or nothing. |
| Move ended | `is_moving_end()` | `1` after the arm stops, `0` while it moves. |
| Stop jog | `M15` written to the SDK's port | Returns once the line is written. |

`set_coords` returns when the arm takes the command, not when it stops. The bridge polls `is_moving_end`, and the scenario waits on `/status`.

## Behavior to know

- The SDK has no timeout, so a silent arm would block a call for ever. The bridge runs each SDK call on one worker thread under a deadline: 5 seconds, and 60 for `/home`.
- A call that misses its deadline answers 504 and stays blocked. Every later call answers 504 until you restart the bridge.
- `/stop` skips the SDK. It writes the stop line to the SDK's port. The line reaches the arm after a 504 and during a long `/home`. Send it before you restart the bridge. A restart does not halt a moving arm.
- One SDK call talks to the arm at a time.
- The `beforeScenario` script writes the bridge's log and process id under `BAJUTSU_SCRATCH_DIR`. One scenario's `beforeScenario` and `afterScenario` commands share that directory.
- The runner copies each command's log into the run's `hooks/` evidence ([config hooks](../../reference/config-hooks.md#running-a-command)).
- The runner starts each `hooks` command in its own process group and sends output to files. A bridge left running does not hold the run open.
- A `cleanup` rule runs on every path, including a cancelled scenario ([phases](../../reference/scenario/phases.md)).
- The `afterScenario` commands run after `cleanup`. The `/stop` call reaches the bridge before the `afterScenario` script ends it.
- A failing `beforeScenario` command fails the scenario before any step. The `afterScenario` commands still run.

## References

- [`pymycobot`](https://pypi.org/project/pymycobot/): the vendor's Python SDK that the bridge calls.
- [ultraArm P340](https://robots.ros.org/ultraarm-p340/): the arm.
- [Scenario steps: data](../../reference/scenario/steps-data.md): the `http` step and its wait form.
- [Config hooks](../../reference/config-hooks.md): `beforeRun`, `afterRun`, and how a command runs.
- [Scenario phases](../../reference/scenario/phases.md): the `cleanup` rules.
