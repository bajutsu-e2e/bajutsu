package dev.bajutsu.android.server

import java.io.OutputStream
import java.nio.charset.StandardCharsets

/** The request was served. */
const val OK_STATUS = "200 OK"

/** The content type of a plain-text reply. */
const val TEXT = "text/plain; charset=utf-8"

/** The request is missing something, or carries something unreadable. */
const val BAD_REQUEST = "400 Bad Request"

/**
 * A resolved-but-changed target: the identity the host sent no longer names the same number of
 * nodes here, so the screen moved between its resolve and this call. 409 rather than 404 —
 * nothing is missing, the state simply conflicts — and the host answers by re-resolving, as the
 * XCUITest channel does for its own stale handles (BE-0289).
 */
const val STALE_STATUS = "409 Conflict"

/**
 * The platform rejected the injection (`UiDevice.click` /
 * `UiAutomation.injectInputEvent` returned false). That is not proof nothing landed: a double
 * tap's second tap can be refused after the first landed, a tap or long press can lose its
 * UP, and an injection timeout can still dispatch afterwards. The host's
 * `adb_resident.act` raises `AdbGestureRejected` for it and does not re-inject by coordinate.
 */
const val INJECT_FAILED_STATUS = "500 Internal Server Error"

/**
 * The device understood a `/type` request and will not perform it on this field. Any non-200
 * fails the step on the host, so the distinct status only keeps the wire honest.
 */
const val UNPROCESSABLE_STATUS = "422 Unprocessable Entity"

/** One reply, computed in full before any of it is written. */
class Answer(
    private val status: String,
    private val contentType: String,
    private val body: ByteArray,
    private val extraHeaders: Map<String, String> = emptyMap(),
) {
    /** Write this reply, signed with [token] over the request's [nonce] when it carried a valid one. */
    fun writeTo(
        out: OutputStream,
        token: String,
        nonce: String?,
    ) {
        val header =
            buildString {
                append("HTTP/1.1 ").append(status).append("\r\n")
                append("Content-Type: ").append(contentType).append("\r\n")
                append("Content-Length: ").append(body.size).append("\r\n")
                for ((name, value) in extraHeaders) append(name).append(": ").append(value).append("\r\n")
                // Signed over the request's nonce, so the host can tell this answer from one made by
                // whatever else might be listening on the port, and from an answer to another request.
                nonce?.let {
                    val code = status.substringBefore(' ').toInt()
                    append(ChannelAuth.ANSWER_HEADER)
                        .append(": ")
                        .append(ChannelAuth.answerSignature(token, it, code, body))
                        .append("\r\n")
                }
                // The connection stays open for the next request on it (BE-0407 unit 21); `Content-Length`
                // above is what lets the client find where this reply ends, so the framing needs nothing
                // more than the header it already sent.
                append("Connection: keep-alive\r\n")
                append("\r\n")
            }
        out.write(header.toByteArray(StandardCharsets.UTF_8))
        out.write(body)
    }
}

/** A reply whose body is plain text; [message] carries its own newline. */
fun textAnswer(
    status: String,
    message: String,
    extraHeaders: Map<String, String> = emptyMap(),
): Answer = Answer(status, TEXT, message.toByteArray(StandardCharsets.UTF_8), extraHeaders)

/**
 * A request the server will not perform, carrying the reply that says why.
 *
 * Deliberately not a [RuntimeException]: `/setPickerValue` answers one of those as a fault of its walk,
 * and must let a refusal through. It carries no stack trace, because a refusal is an ordinary answer.
 */
class Refusal(
    /** The reply to send instead. */
    val answer: Answer,
) : Exception(null, null, false, false)

/** Stop serving this request and answer [status] with [message] instead. */
fun refuse(
    status: String,
    message: String,
): Nothing = throw Refusal(textAnswer(status, message))
