# Drive an ultraArm from a scenario

Move an Elephant Robotics ultraArm P340 from a scenario. A small HTTP bridge drives the arm through the vendor's SDK. The scenario calls the bridge with `http` steps. The scenario starts and stops the bridge itself. The page covers the bridge and the scenario that moves the arm. It also lists the checks to run on a real arm first.

To hold a phone at the arm's tip, see [the phone mount](phone-mount.md).

> **Use at your own risk.** This guide and its bridge are provided as is, with no warranty. Bajutsu does not guarantee that they work, or that they are safe for your arm, your phone, or the people around them. Test with `--fake` first, keep the emergency stop within reach, and take full responsibility for what the arm does.

## Prerequisites

- Bajutsu installed, on a machine with the arm connected over USB.
- For a real arm: Python 3 with the vendor's SDK (`pip install pymycobot`). The emulator needs neither the SDK nor an arm.
- The serial port name your operating system gives the arm.
- Chromium, which the guide's web target launches before the first step. See [quickstart](../../../start/quickstart.md#if-chromium-is-not-found).

## What is in the folder

Every path below starts from this page's folder; the files sit in its `bridge/` subfolder.

| File | Role |
|---|---|
| [`bridge/arm_bridge.py`](bridge/arm_bridge.py) | The bridge. It calls the vendor's SDK and answers the scenario over HTTP. `--fake` emulates the arm. |
| [`bridge/arm.config.yaml`](bridge/arm.config.yaml) | The target the scenarios run on. |
| [`bridge/scenarios/arm-move.yaml`](bridge/scenarios/arm-move.yaml) | Carries the bridge's start and stop as inline scripts. Starts the bridge, homes, moves, waits for idle, checks that the bridge refuses an angle outside an axis range, releases the servos, and stops the bridge. |

The bridge holds the arm's SDK calls and axis limits. The `http` steps run in the runner process and need no capability from the target ([steps-data](../../../reference/scenario/steps-data.md)). The same scenario works on any target.

## Run it against the emulator

1. Change to the folder.

   ```bash
   cd docs/guides/hardware/ultraarm/bridge
   ```

2. Run the scenario file. Without `ARM_SERIAL_PORT`, the `beforeScenario` script launches the bridge with `--fake`.

   ```bash
   bajutsu run --config arm.config.yaml --target arm-rig --scenario scenarios/arm-move.yaml
   ```

   The run prints a `beforeScenario` and an `afterScenario` line for each scenario. It ends with `PASS` and the path of the run's `manifest.json`.

## Check a real arm before the first move

Run these once with the bridge started by hand. Keep the arm clear of the phone and the stand.

1. Start the bridge on the arm's port. It opens the port at 115200 baud, the P340's speed.
   `--port auto` picks the one `/dev/cu.usbserial-*` or `/dev/cu.wchusbserial*` port. It refuses to start when two or more match.
   `ARM_SERIAL_PORT=auto` does the same for the scenario.

   ```bash
   python3 arm_bridge.py --port /dev/cu.usbserial-110
   ```

2. Home the arm and read its status.

   ```bash
   curl -X POST localhost:8790/home
   curl localhost:8790/status
   ```

   `/home` must return 200.
   The first `/status` after it reports `moving`.
   The bridge needs two matching reads, so the next one returns `idle`.
   A 504 means the arm did not answer in time.

3. Confirm each point the bridge assumes about your arm.
   - Opening the port does not move the arm.
   - `/status` reports `moving` right after a `/move_angles` and `idle` once the arm stops.
   - `/stop` halts a queued move. The cleanup rule depends on it.
   - `JOINT_LIMITS` keeps the arm clear of the phone and the stand. Tighten it where it does not.

## Run the scenario against the arm

Export the port and run the same command. The runner passes the variable to the `beforeScenario` script.
The bridge runs under `python3` unless `ARM_PYTHON` names another interpreter.
Set `ARM_PYTHON` to the interpreter that has `pymycobot` when `bajutsu` runs in another environment.
Without it the bridge exits on its import, and the script reports that the bridge did not answer.

```bash
ARM_PYTHON=/path/to/venv/bin/python \
ARM_SERIAL_PORT=/dev/cu.usbserial-110 \
  bajutsu run --config arm.config.yaml --target arm-rig --scenario scenarios/arm-move.yaml
```

To keep the bridge up between runs, start `arm_bridge.py` once under a service manager. The `beforeScenario` script then exits at once, because `/health` already answers. The `afterScenario` script stops a bridge it launched itself. It reads the process id it wrote under `BAJUTSU_SCRATCH_DIR`. A resident bridge leaves no such file, so the script leaves it running.

A physical arm serves one scenario at a time. Run these scenarios without `--workers`, because each scenario starts and stops the bridge.

## The scenario

The scenario's own `hooks` start the bridge before the scenario and stop it after. A relative path in `cmd` resolves against the scenario file's directory. The runner splits a `cmd` with shell quoting rules and runs it without a shell. `bash -c '...'` passes a multi-line script as one argument. That script cannot hold a single quote. The scenario waits for the end of the move with the `http` wait form. It repeats `GET /status` until `state` is `idle` or `timeout` passes. A 409 from the bridge fails the step at once through `failOn` ([steps-data](../../../reference/scenario/steps-data.md#http)).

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
        detach=$(command -v setsid || true)
        nohup $detach "${ARM_PYTHON:-python3}" ../arm_bridge.py --http-port "$port" $link \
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
      timeout: 30
      cmd: |
        bash -c '
        pidfile="$BAJUTSU_SCRATCH_DIR/arm-bridge.pid"
        [ -f "$pidfile" ] || exit 0
        pid=$(cat "$pidfile")
        kill "$pid" 2>/dev/null || true
        for _ in $(seq 1 50); do kill -0 "$pid" 2>/dev/null || break; sleep 0.2; done
        kill -9 "$pid" 2>/dev/null || true
        echo "--- arm-bridge.log"
        cat "$BAJUTSU_SCRATCH_DIR/arm-bridge.log" 2>/dev/null || true
        '
steps:
  - http: { method: POST, url: "http://127.0.0.1:8790/home", status: 200, requestTimeout: 60 }
  - http:
      method: POST
      url: http://127.0.0.1:8790/move_angles
      headers: { Content-Type: application/json }
      body: '{"j1": 0, "j2": -14, "j3": 10, "speed": 80}'
      status: 202
  - http:
      method: GET
      url: http://127.0.0.1:8790/status
      timeout: 20
      interval: 0.5
      until: { json: { path: state, equals: idle } }
      failOn: { json: { path: error, matches: ".+" } }
cleanup:
  - on: always
    steps:
      - http: { method: POST, url: "http://127.0.0.1:8790/stop", status: 200 }
      - http: { method: POST, url: "http://127.0.0.1:8790/release", status: 200 }
```

## Bridge API

✅ blocks until the arm finishes, ❌ returns once the arm has the command.

| Request | SDK call | Waits | Answers |
|---|---|---|---|
| `GET /health` | none | ❌ | 200 `{"ok": true}` |
| `POST /home` | `go_zero` | ✅ | 200 after homing |
| `POST /move_angles` with `j1`, `j2`, `j3`, optional `speed` | `set_angles` | ❌ | 202 `{"queued": true}` |
| `POST /move` with `x`, `y`, `z`, optional `speed` | `set_coords` | ❌ | 202 `{"queued": true}` |
| `GET /status` | `get_angles_info`, `get_coords_info` | ❌ | 200 `{"state": "idle" or "moving", "angles": [j1, j2, j3], "pose": [x, y, z]}`, or 409 |
| `POST /stop` | `set_jog_stop` | ✅ | 200 once the jog stop is sent |
| `POST /release` | `release_all_servos` | ✅ | 200 once the servos are released |

- `j1`, `j2`, and `j3` are degrees. `x`, `y`, and `z` are millimetres.
- `speed` is 1 to 100 and defaults to 50. The SDK accepts up to 200.
- A real P340 made a noise at speed 150. It stayed quiet up to 100.
- The angle ranges are -150 to 170 for `j1`, -20 to 90 for `j2`, and -5 to 110 for `j3`.
- The point ranges are -360 to 365.55 for `x`, -365.55 to 365.55 for `y`, and -140 to 130 for `z`.
- A value outside its range, or a malformed body, answers 400 with the reason.
- The point box is wider than what the arm reaches.
- The firmware turns a point into angles. It does not refuse a point that needs an angle outside its range.
- `x=150, y=0, z=60` needs `j2` of -36.8, below the -20 limit.
- Every `/status` read checks the angles. An angle over 0.5 degrees out of range stops the arm and answers 409.
- The arm presses on its stop until that read arrives.
  Prefer `/move_angles`, which checks the angles before the arm moves.
- An arm still for 3 seconds short of its target gets the same 409.
  The bridge stops it first.
  The firmware halts a move without an error when the pose is mechanically impossible.
  The 409 message names the angles where the arm stopped.
- A 409 stays latched: every later `/status` answers it until the next `/move`, `/move_angles` or `/home`.
- A silent arm answers 504.
- The bridge binds to `127.0.0.1` and has no authentication. Keep it on the loopback address.

## The SDK calls

The bridge calls the vendor's `ultraArmP340` class in `pymycobot`. The SDK talks to the arm over USB serial.

| Purpose | SDK call | Result the bridge reads |
|---|---|---|
| Coordinate mode | `set_mode(0)` | Absolute coordinates. The bridge sends it when it opens the port. |
| Speed mode | `set_speed_mode(0)` | One speed, with no acceleration. The bridge sends it when it opens the port. |
| Home | `go_zero()` | Returns once the arm reports it is home. |
| Move | `set_angles([j1, j2, j3], speed)` | Returns once the arm has the command. |
| Move to a point | `set_coords([x, y, z], speed)` | Returns once the arm has the command. |
| Angles | `get_angles_info()` | A list of angles, or nothing. The bridge also decides from it that a move ended. |
| Position | `get_coords_info()` | A list of coordinates, or nothing. |
| Stop jog | `set_jog_stop()` | Returns once the arm acknowledges the stop. |
| Release | `release_all_servos()` | The arm goes limp and sags under its own weight. |
| Close | `close()` | Closes the serial port. |

`set_angles` and `set_coords` return when the arm takes the command, not when it stops. The scenario waits on `/status`.
The bridge calls the arm idle once the angles of two reads in a row agree to 0.1 degrees.
After `/move_angles` every axis must also be within 1 degree of its target.
After `/move` the position must be within 1 mm of the point.
The SDK's `is_moving_end()` answers 0 on a P340, moving or at rest.
The bridge does not use it.
An obstacle holds an axis short of its target.
The stall rule stops the arm. `/status` answers 409.
The scenarios' `failOn` makes that 409 fail the step.

## Behavior to know

- The SDK has no timeout, so a silent arm would block a call for ever. The bridge runs each SDK call on one worker thread under a deadline: 5 seconds, and 60 for `/home`.
- A call that misses its deadline answers 504 and stays blocked. Every later call answers 504 until you restart the bridge.
- Every arm command goes through the SDK, `/stop` included.
- `/stop` waits behind a call that is still running. It answers 504 during a long `/home` or after another 504.
- Restarting the bridge does not halt a moving arm.
- One SDK call talks to the arm at a time.
- The firmware keeps the two modes across sessions, so the bridge sets them each time it starts.
- Each scenario homes the arm first. Each ends with `/stop` and `/release` in its `cleanup`.
- The bridge releases the servos and closes the port on SIGTERM or SIGINT.
  The arm goes limp even when a scenario stops before its first step.
- A released arm sags under its own weight. Keep the area under it clear.
- The `beforeScenario` script writes the bridge's log and process id under `BAJUTSU_SCRATCH_DIR`. One scenario's `beforeScenario` and `afterScenario` commands share that directory.
- The `afterScenario` script ends the bridge and prints the bridge's log.
- It sends `kill -9` when the bridge does not exit in 10 seconds.
- The log lands in the run's `hooks/afterScenario` evidence, so a stuck SDK call leaves its trace.
- The runner copies each command's log into the run's `hooks/` evidence ([config hooks](../../../reference/config-hooks.md#running-a-command)).
- The runner starts each `hooks` command in its own process group and sends output to files. A bridge left running does not hold the run open.
- A `cleanup` rule runs on every path, including a cancelled scenario ([phases](../../../reference/scenario/phases.md)).
- The `afterScenario` commands run after `cleanup`. The `/stop` call reaches the bridge before the `afterScenario` script ends it.
- A failing `beforeScenario` command fails the scenario before any step. The `afterScenario` commands still run.

## References

- [`pymycobot`](https://pypi.org/project/pymycobot/): the vendor's Python SDK that the bridge calls.
- [ultraArm P340](https://robots.ros.org/ultraarm-p340/): the arm.
- [Scenario steps: data](../../../reference/scenario/steps-data.md): the `http` step and its wait form.
- [Config hooks](../../../reference/config-hooks.md): `beforeRun`, `afterRun`, and how a command runs.
- [Scenario phases](../../../reference/scenario/phases.md): the `cleanup` rules.
