package dev.bajutsu.android

import android.util.Log
import okhttp3.Call
import okhttp3.Callback
import okhttp3.Dispatcher
import okhttp3.Headers
import okhttp3.Interceptor
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.ResponseBody
import okhttp3.ResponseBody.Companion.asResponseBody
import okio.Buffer
import okio.ForwardingSource
import okio.Source
import okio.buffer
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * In-app network observation for bajutsu on Android — the OkHttp peer of BajutsuKit's `URLProtocol`.
 *
 * When bajutsu runs a scenario it starts a collector on the host's `127.0.0.1:<port>`, bridges it to
 * the emulator with `adb reverse` (BE-0283), and injects its URL into the app as the
 * `BAJUTSU_COLLECTOR` intent extra. Unlike iOS's `URLProtocol` — which swizzles into every
 * `URLSession` transparently — Android has no single OS-level HTTP hook that reaches every client, so
 * the app under test adds one line, `.addInterceptor(BajutsuNet.interceptor())`, to its
 * `OkHttpClient.Builder`. The interceptor reports each exchange whose response body the app reads or
 * closes to the collector, where a step's `request` assertion checks it. It copies that body as the
 * app reads it rather than ahead of it, so observing never delays the response; a body left open with
 * less than [BODY_COPY_LIMIT] read is never reported. The JSON it POSTs mirrors bajutsu's `NetworkExchange`
 * (`bajutsu/common/evidence/network/network_exchange.py`) field-for-field, so the collector and the
 * assertion pipeline need no change.
 *
 * **Test/debug only.** It captures headers and bodies. Reporting is inert until [configure] finds
 * `BAJUTSU_COLLECTOR`, so the interceptor is harmless to leave installed, but gate the [configure]
 * call on a test/debug flag the same way the clipboard receiver is, so a release build never reports.
 */
object BajutsuNet {
    // The collector URL and its per-run shared token (`BAJUTSU_COLLECTOR_TOKEN`), as one unit. A single
    // `@Volatile` reference set with one assignment, so a request racing [configure] can never observe
    // a URL with a stale/absent token (two separate `@Volatile` fields could, and the tokenless report
    // would then be 401'd by the collector).
    private data class CollectorConfig(
        val url: String,
        val token: String?,
    )

    @Volatile private var config: CollectorConfig? = null

    private const val TAG = "BajutsuNet"

    private const val SWITCHING_PROTOCOLS = 101
    private const val NO_CONTENT = 204
    private const val NOT_MODIFIED = 304
    private val BODILESS_STATUSES = setOf(SWITCHING_PROTOCOLS, NO_CONTENT, NOT_MODIFIED)

    // Bound each body copy so a large transfer is never buffered whole just to report it.
    private const val BODY_COPY_LIMIT = 64L * 1024

    private val JSON = "application/json".toMediaType()

    // A dedicated client for the report POST, so the report is never itself intercepted (mirrors
    // iOS's separate reportSession). Built lazily the first time an exchange is reported.
    //
    // One call at a time, first in first out: the collector keeps exchanges in arrival order, so
    // arrival must follow the order in which this interceptor reports, which POSTs on parallel
    // connections would break. That order is report order, not completion order: a response the app
    // keeps reading (an event stream, a 101, a body past BODY_COPY_LIMIT) is reported before it ends.
    // The call timeout bounds how long a collector that stops answering holds back the reports queued
    // behind it.
    private val reportClient by lazy {
        OkHttpClient
            .Builder()
            .dispatcher(Dispatcher().apply { maxRequests = 1 })
            .callTimeout(REPORT_TIMEOUT_SECONDS, TimeUnit.SECONDS)
            .build()
    }
    private const val REPORT_TIMEOUT_SECONDS = 10L

    /**
     * Enable reporting from the launch env, mirroring iOS's `startIfEnabled`.
     *
     * A no-op unless `BAJUTSU_COLLECTOR` is present, so calling it unconditionally is safe; on Android
     * the launch env arrives as intent extras, read once at launch (the same map `MainActivity`
     * already builds). Call it before the first network request so the interceptor observes from the
     * start.
     */
    fun configure(env: Map<String, String>) {
        val url = env["BAJUTSU_COLLECTOR"] ?: return
        config = CollectorConfig(url, env["BAJUTSU_COLLECTOR_TOKEN"])
    }

    /** The interceptor the app adds to its `OkHttpClient.Builder`; inert until [configure] runs. */
    fun interceptor(): Interceptor =
        Interceptor { chain ->
            val cfg = config
            if (cfg == null) chain.proceed(chain.request()) else exchange(chain, cfg)
        }

    private fun exchange(
        chain: Interceptor.Chain,
        cfg: CollectorConfig,
    ): Response {
        val request = chain.request()
        val startedAt = System.currentTimeMillis()
        val response =
            try {
                chain.proceed(request)
            } catch (e: IOException) {
                // The exchange failed at the transport layer (timeout, connection refused, DNS). iOS
                // reports these too (via didCompleteWithError, status absent), so a `request` assertion
                // and network.json see the attempt rather than nothing. Report, then rethrow so the
                // app's own call fails exactly as it would have without the interceptor.
                runCatching { reportFailure(cfg, request, e, System.currentTimeMillis() - startedAt) }
                    .onFailure { Log.w(TAG, "failed to report failed exchange to the collector", it) }
                throw e
            }
        return observe(cfg, request, response, System.currentTimeMillis() - startedAt)
    }

    // Never reads the body itself: waiting here for bytes (as `peekBody` does) would withhold the
    // response from the app until a streaming or long-poll endpoint had sent enough of them.
    private fun observe(
        cfg: CollectorConfig,
        request: Request,
        response: Response,
        durationMs: Long,
    ): Response {
        // The request side is copied now, not when the response body ends: by then the app may have
        // released what its request body reads from, such as an upload's temp file.
        val payload =
            runCatching { basePayload(request, durationMs) }
                .onFailure { Log.w(TAG, "failed to report exchange to the collector", it) }
                .getOrNull()
                ?: return response
        val body = response.body
        if (body == null || !hasCopyableBody(request, response, body)) {
            report(cfg, payload, response, null)
            return response
        }
        val copying =
            CopyingSource(body.source()) { copy, failure ->
                val text = copy.takeIf { it.size > 0 }?.let { decodedText(body, it) }
                report(cfg, payload, response, text, failure)
            }
        return response
            .newBuilder()
            .body(copying.buffer().asResponseBody(body.contentType(), body.contentLength()))
            .build()
    }

    // False where the app may never read the body (so waiting for it would lose the exchange), or
    // where the stream has no end to wait for. A 101's body also belongs to the upgraded protocol.
    private fun hasCopyableBody(
        request: Request,
        response: Response,
        body: ResponseBody,
    ): Boolean {
        val type = body.contentType()
        val isEventStream = type?.type == "text" && type.subtype == "event-stream"
        return !isEventStream &&
            request.method != "HEAD" &&
            response.code !in BODILESS_STATUSES &&
            body.contentLength() != 0L
    }

    /**
     * Passes the response body through to the app, keeping the first [BODY_COPY_LIMIT] bytes it reads.
     *
     * [onDone] runs once, at whichever comes first: the end of the stream, a full copy, a read
     * failure, or `close()`. A read failure is passed along with the copy.
     */
    private class CopyingSource(
        delegate: Source,
        private val onDone: (Buffer, IOException?) -> Unit,
    ) : ForwardingSource(delegate) {
        private val copy = Buffer()
        private val done = AtomicBoolean(false)

        override fun read(
            sink: Buffer,
            byteCount: Long,
        ): Long {
            val read =
                try {
                    super.read(sink, byteCount)
                } catch (e: IOException) {
                    finish(e)
                    throw e
                }
            if (read > 0 && !done.get()) {
                sink.copyTo(copy, sink.size - read, minOf(read, BODY_COPY_LIMIT - copy.size))
            }
            if (read == -1L || copy.size >= BODY_COPY_LIMIT) finish()
            return read
        }

        override fun close() {
            finish()
            super.close()
        }

        private fun finish(failure: IOException? = null) {
            if (done.compareAndSet(false, true)) onDone(copy, failure)
        }
    }

    // Runs inside the app's own call or body read, so a failure here (a JSONException, say) must
    // never escape: it would fail a request whose network response was fine.
    private fun report(
        cfg: CollectorConfig,
        payload: JSONObject,
        response: Response,
        responseBody: String?,
        failure: IOException? = null,
    ) {
        runCatching {
            payload
                .put("status", response.code)
                .put("responseHeaders", headersJson(response.headers))
            responseBody?.let { payload.put("responseBody", it) }
            // Beside the status, as iOS reports a transfer that broke off after the response arrived.
            failure?.let { payload.put("error", it.toString()) }
            post(cfg, payload)
        }.onFailure { Log.w(TAG, "failed to report exchange to the collector", it) }
    }

    private fun reportFailure(
        cfg: CollectorConfig,
        request: Request,
        cause: IOException,
        durationMs: Long,
    ) {
        // No response reached the interceptor, so status/responseHeaders/responseBody are absent —
        // NetworkExchange accepts a null status, matching iOS's failed-exchange report.
        post(cfg, basePayload(request, durationMs).put("error", cause.toString()))
    }

    // The request-side payload common to a completed and a failed exchange. Field names / shape mirror
    // NetworkExchange (bajutsu/common/evidence/network/network_exchange.py); startedAt is omitted, as
    // on iOS — the collector timestamps arrival itself.
    private fun basePayload(
        request: Request,
        durationMs: Long,
    ): JSONObject {
        val payload =
            JSONObject()
                .put("method", request.method)
                .put("url", request.url.toString())
                .put("path", request.url.encodedPath) // path only (no query), for matching
                .put("durationMs", durationMs.toDouble())
                .put("requestHeaders", headersJson(request.headers))
        requestBody(request)?.let { payload.put("requestBody", it) }
        return payload
    }

    private fun post(
        cfg: CollectorConfig,
        payload: JSONObject,
    ) {
        val post =
            Request
                .Builder()
                .url(cfg.url)
                .post(payload.toString().toRequestBody(JSON))
                .apply { cfg.token?.let { header("Authorization", "Bearer $it") } }
                .build()
        // Fire-and-forget: a report must never block or fail the app's own request, but a failure here
        // must still leave a trace — otherwise a `request` assertion just fails with "exchange not
        // observed" and nothing points at the real cause. Both a transport failure (collector
        // unreachable, tunnel torn down mid-request) and a rejection by the collector (a 401 on a
        // missing/mismatched token, a 5xx) are logged.
        reportClient.newCall(post).enqueue(
            object : Callback {
                override fun onFailure(
                    call: Call,
                    e: IOException,
                ) {
                    Log.w(TAG, "failed to POST exchange to the collector", e)
                }

                override fun onResponse(
                    call: Call,
                    response: Response,
                ) {
                    if (!response.isSuccessful) {
                        Log.w(TAG, "collector rejected the exchange report (HTTP ${response.code})")
                    }
                    response.close()
                }
            },
        )
    }

    private fun requestBody(request: Request): String? {
        val body = request.body ?: return null
        // A one-shot or duplex body can be written only once (by the network call itself), so copying
        // it here would corrupt the request; skip those rather than break the app under test.
        if (body.isOneShot() || body.isDuplex()) return null
        // Bound like the response body (BODY_COPY_LIMIT): an unknown or large body is skipped rather
        // than fully materialized into memory just to report it.
        val length = body.contentLength()
        if (length < 0 || length > BODY_COPY_LIMIT) return null
        return runCatching {
            Buffer().also { body.writeTo(it) }.readUtf8().takeIf { it.isNotEmpty() }
        }.getOrNull()
    }
}

internal fun headersJson(headers: Headers): JSONObject {
    val obj = JSONObject()
    for (i in 0 until headers.size) obj.put(headers.name(i), headers.value(i))
    return obj
}

// Decoded by OkHttp, so the charset and BOM rules match what the app's own `string()` applies.
internal fun decodedText(
    body: ResponseBody,
    copy: Buffer,
): String? = runCatching { copy.asResponseBody(body.contentType(), copy.size).string() }.getOrNull()
