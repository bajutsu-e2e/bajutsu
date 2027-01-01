package dev.bajutsu.android

import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.Response
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.QueueDispatcher
import okhttp3.mockwebserver.SocketPolicy
import okio.Buffer
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.test.AfterTest
import kotlin.test.BeforeTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull

class BajutsuNetTest {
    private val server = MockWebServer()
    private val collector = MockWebServer()
    private val client =
        OkHttpClient
            .Builder()
            .addInterceptor(BajutsuNet.interceptor())
            .readTimeout(2, TimeUnit.SECONDS)
            .build()

    @BeforeTest
    fun start() {
        server.start()
        collector.start()
        repeat(2) { collector.enqueue(MockResponse()) }
        BajutsuNet.configure(mapOf("BAJUTSU_COLLECTOR" to collector.url("/").toString()))
    }

    @AfterTest
    fun stop() {
        server.shutdown()
        collector.shutdown()
    }

    private fun call(
        response: MockResponse,
        method: String = "GET",
    ): Response {
        server.enqueue(response)
        val request =
            Request
                .Builder()
                .url(server.url("/path"))
                .method(method, null)
                .build()
        return client.newCall(request).execute()
    }

    private fun report(waitSeconds: Long = 5): JSONObject? =
        collector.takeRequest(waitSeconds, TimeUnit.SECONDS)?.let { JSONObject(it.body.readUtf8()) }

    // Sends a first piece, then stalls well past the client's read timeout: the shape of a stream that
    // has more to say. A client that waits for the whole (or 64 KiB of the) body times out.
    private fun stalling(contentType: String) =
        MockResponse()
            .setHeader("Content-Type", contentType)
            .setChunkedBody("data: one\n\n".repeat(2), 11)
            .throttleBody(16, 4, TimeUnit.SECONDS)

    private fun complete(path: String) {
        server.enqueue(MockResponse())
        client.newCall(Request.Builder().url(server.url(path)).build()).execute().use { it.body!!.string() }
    }

    // Answers the first report as `first` says and every later one at once.
    private fun answerReports(first: MockResponse) {
        collector.dispatcher = QueueDispatcher()
        collector.enqueue(first)
        collector.enqueue(MockResponse())
    }

    // The collector orders exchanges by arrival, so a report must not leave while an earlier one is
    // still in flight.
    @Test
    fun reportArrivesAfterThePrevious() {
        answerReports(MockResponse().setHeadersDelay(3, TimeUnit.SECONDS))
        complete("/first")
        complete("/second")
        assertEquals("/first", assertNotNull(report()).getString("path"))
        assertNull(report(waitSeconds = 1), "sent while the first report was unanswered")
        assertEquals("/second", assertNotNull(report()).getString("path"))
    }

    @Test
    fun unansweredReportIsNotWaitedOn() {
        answerReports(MockResponse().setSocketPolicy(SocketPolicy.NO_RESPONSE))
        complete("/first")
        complete("/second")
        assertEquals("/first", assertNotNull(report()).getString("path"))
        assertEquals("/second", assertNotNull(report(waitSeconds = 20)).getString("path"))
    }

    @Test
    fun eventStreamIsReportedAtOnce() {
        call(stalling("text/event-stream")).use { response ->
            assertEquals("data: one", response.body!!.source().readUtf8LineStrict())
            val report = assertNotNull(report())
            assertEquals(200, report.getInt("status"))
            assertFalse(report.has("responseBody"))
        }
    }

    @Test
    fun chunkedStreamIsNotHeldBack() {
        call(stalling("application/x-ndjson")).use { response ->
            assertEquals("data: one", response.body!!.source().readUtf8LineStrict())
            assertNull(report(waitSeconds = 1), "reported before the body ended")
        }
        assertEquals("data: one\n", assertNotNull(report()).getString("responseBody").take(10))
    }

    @Test
    fun bodyReadToTheEndIsReportedOnce() {
        call(MockResponse().setBody("""{"ok":true}""")).use { response ->
            assertEquals("""{"ok":true}""", response.body!!.string())
        }
        assertEquals("""{"ok":true}""", assertNotNull(report()).getString("responseBody"))
        assertNull(report(waitSeconds = 1))
    }

    @Test
    fun largeBodyIsReportedTruncated() {
        val body = "a".repeat(200_000)
        call(MockResponse().setBody(body)).use { response -> assertEquals(body, response.body!!.string()) }
        assertEquals(64 * 1024, assertNotNull(report()).getString("responseBody").length)
    }

    @Test
    fun bodyClosedUnreadIsReported() {
        call(MockResponse().setBody("ignored")).close()
        val report = assertNotNull(report())
        assertEquals(200, report.getInt("status"))
        assertFalse(report.has("responseBody"))
    }

    @Test
    fun bodilessIsReportedUnclosed() {
        val response = call(MockResponse().setResponseCode(204))
        assertEquals(204, assertNotNull(report()).getInt("status"))
        response.close()
    }

    // A HEAD response states the resource's length but carries no body for the app to read.
    @Test
    fun headIsReportedUnclosed() {
        val response = call(MockResponse().setHeader("Content-Length", "10"), method = "HEAD")
        assertFalse(assertNotNull(report()).has("responseBody"))
        response.close()
    }

    // An app may delete an upload's temp file once `execute()` returns, before it reads the response.
    @Test
    fun requestBodyIsCopiedEarly() {
        val upload = File.createTempFile("upload", ".txt").apply { writeText("payload") }
        server.enqueue(MockResponse().setBody("ok"))
        val request =
            Request
                .Builder()
                .url(server.url("/path"))
                .post(upload.asRequestBody())
                .build()
        client.newCall(request).execute().use { response ->
            upload.delete()
            response.body!!.string()
        }
        assertEquals("payload", assertNotNull(report()).optString("requestBody"))
    }

    @Test
    fun failedReadThrowsAndIsReported() {
        val truncated =
            MockResponse()
                .setBody(Buffer().writeUtf8("a".repeat(1000)))
                .setSocketPolicy(SocketPolicy.DISCONNECT_DURING_RESPONSE_BODY)
        call(truncated).use { response -> assertFailsWith<IOException> { response.body!!.string() } }
        val report = assertNotNull(report())
        assertEquals(200, report.getInt("status"))
        assertFalse(report.getString("error").isEmpty())
    }

    // A transport failure reaches the interceptor with no response, so the report says why it
    // failed rather than only that nothing completed.
    @Test
    fun transportFailureHasError() {
        server.enqueue(MockResponse().setSocketPolicy(SocketPolicy.NO_RESPONSE))
        val request = Request.Builder().url(server.url("/path")).build()
        assertFailsWith<IOException> { client.newCall(request).execute() }
        val report = assertNotNull(report())
        assertEquals("/path", report.getString("path"))
        assertFalse(report.has("status"))
        assertFalse(report.getString("error").isEmpty())
    }
}
