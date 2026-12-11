# Hardware integration

Drive physical hardware from a scenario, such as a robot arm that touches a phone. The device protocol lives in a separate process. The scenario talks to that process with `http` steps. The runner and the drivers learn nothing about the device.

> **Use at your own risk.** The hardware guides are provided as is, with no warranty. Bajutsu does not guarantee that they work or that they are safe. You take full responsibility for what the hardware does.

| Page | Covers |
|---|---|
| [ultraArm](ultraarm/README.md) | Moving an Elephant Robotics ultraArm P340 through a local HTTP bridge, with the bridge code, config, and scenario. |
| [ultraArm phone mount](ultraarm/phone-mount.md) | Printing a mount that holds a phone at the arm's tip, with the model files. |

## The pattern

1. Write a small server that owns the device. It holds the device's SDK or protocol, and the limits. It also checks that a move ended.
2. Start it from the scenario's `hooks.beforeScenario` list and stop it from `hooks.afterScenario`. A config's `hooks.beforeRun` and `afterRun` lists do the same once per run. See [phases](../../reference/scenario/phases.md) and [config hooks](../../reference/config-hooks.md).
3. Call it with [`http` steps](../../reference/scenario/steps-data.md#http). Wait with the `http` wait form, never with a fixed pause.
4. Stop the device from a `cleanup` rule with `on: always`. A broken step then cannot leave it moving. See [phases](../../reference/scenario/phases.md).

Each exchange lands in the run's network record. The run alone shows what went wrong in a bad move.
