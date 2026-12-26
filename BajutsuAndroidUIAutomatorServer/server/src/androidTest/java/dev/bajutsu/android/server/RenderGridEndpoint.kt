package dev.bajutsu.android.server

import android.graphics.Bitmap
import android.os.SystemClock

// The shape and capture time of a `/render-grid` reply, whose body is the cells alone.
private const val GRID_COLUMNS_HEADER = "X-Bajutsu-Grid-Columns"
private const val GRID_ROWS_HEADER = "X-Bajutsu-Grid-Rows"
private const val GRID_CAPTURED_AT_HEADER = "X-Bajutsu-Grid-Captured-At"

// How long a `/render-grid` waits for a capture to become available, and how often it asks.
private const val CAPTURE_BUDGET_MS = 1_500L
private const val CAPTURE_POLL_MS = 50L

/**
 * Answer `GET /render-grid?cell=<pixels>`: one mean-luminance byte per cell of the screen
 * (BE-0547 unit 3).
 *
 * The grid is computed here, so no image is encoded and no `screencap` subprocess runs, and only
 * the cells cross the transport. The body is the cells in row order; the grid's shape and capture
 * time ride in headers. The capture time is read *before* the screenshot, so a grid never claims
 * to be newer than its pixels. It is on the same clock `GET /clock` answers with.
 */
internal fun answerRenderGrid(request: Request): Answer {
    val cell =
        request.param("cell")?.toIntOrNull()?.takeIf { it > 0 }
            ?: refuse(BAD_REQUEST, "no usable cell\n")
    val (capturedAt, shot) =
        captureWhenAvailable() ?: refuse(INJECT_FAILED_STATUS, "no screenshot\n")
    // The capture may be a hardware bitmap, whose pixels cannot be read directly.
    val readable =
        if (shot.config == Bitmap.Config.ARGB_8888) {
            shot
        } else {
            val copy = shot.copy(Bitmap.Config.ARGB_8888, false)
            shot.recycle()
            copy ?: refuse(INJECT_FAILED_STATUS, "no readable bitmap\n")
        }
    val columns = (readable.width + cell - 1) / cell
    val rows = (readable.height + cell - 1) / cell
    val luma = luminanceGrid(readable, cell, columns, rows)
    readable.recycle()
    return Answer(
        OK_STATUS,
        "application/octet-stream",
        luma,
        mapOf(
            GRID_COLUMNS_HEADER to columns.toString(),
            GRID_ROWS_HEADER to rows.toString(),
            GRID_CAPTURED_AT_HEADER to capturedAt.toString(),
        ),
    )
}

// The screen and the device-clock time read just before it, or null once the budget is spent.
//
// `takeScreenshot` returns null while the compositor has no frame to hand out, which an emulator
// does briefly while a window animates in, such as the keyboard. Retrying until a capture exists
// is a condition wait with a ceiling, not a fixed pause.
private fun captureWhenAvailable(): Pair<Long, Bitmap>? {
    val automation = uiAutomation()
    val deadline = SystemClock.uptimeMillis() + CAPTURE_BUDGET_MS
    while (true) {
        val capturedAt = SystemClock.uptimeMillis()
        automation.takeScreenshot()?.let { return Pair(capturedAt, it) }
        if (SystemClock.uptimeMillis() >= deadline) return null
        SystemClock.sleep(CAPTURE_POLL_MS)
    }
}

// The mean luminance of each `cell`-pixel square, in row order.
//
// One band of cell rows is read at a time, so the whole screen is never held twice. A cell at the
// right or bottom edge averages only the pixels that exist. The weights are Rec. 601's, in 8-bit
// fixed point.
private fun luminanceGrid(
    bitmap: Bitmap,
    cell: Int,
    columns: Int,
    rows: Int,
): ByteArray {
    val width = bitmap.width
    val luma = ByteArray(columns * rows)
    val band = IntArray(width * cell)
    val sums = LongArray(columns)
    for (row in 0 until rows) {
        val top = row * cell
        val height = minOf(cell, bitmap.height - top)
        bitmap.getPixels(band, 0, width, 0, top, width, height)
        sums.fill(0L)
        for (y in 0 until height) {
            val offset = y * width
            for (x in 0 until width) {
                val color = band[offset + x]
                val red = color shr 16 and 0xFF
                val green = color shr 8 and 0xFF
                val blue = color and 0xFF
                val weighted = 77 * red + 150 * green + 29 * blue
                sums[x / cell] += (weighted shr 8).toLong()
            }
        }
        for (column in 0 until columns) {
            val pixels = minOf(cell, width - column * cell) * height
            luma[row * columns + column] = (sums[column] / pixels).toByte()
        }
    }
    return luma
}
