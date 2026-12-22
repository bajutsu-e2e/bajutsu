package dev.bajutsu.android.server

// The number GET /health states (BE-0563). The host requires an exact match with its own
// `ANDROID_RUNNER_PROTOCOL` (`bajutsu/common/devices/runner_protocol.py`), so raise both
// together when the two sides stop being compatible.
internal const val RUNNER_PROTOCOL = 2
