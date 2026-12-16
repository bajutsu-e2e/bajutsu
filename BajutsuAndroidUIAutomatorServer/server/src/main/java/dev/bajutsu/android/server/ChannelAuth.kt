package dev.bajutsu.android.server

import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.util.Base64
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/**
 * The signed scheme the host and the resident server authenticate each other with.
 *
 * Loopback on a device is shared by every app installed on it, so the socket alone says nothing
 * about who is on the other end. The host makes a secret for each launch and hands it over as an
 * instrumentation argument; each request is signed with it, and each answer is signed back over the
 * request's nonce. The secret itself never crosses the socket.
 *
 * The bytes are those of the host's `bajutsu/common/evidence/network/_hmac_auth.py`, with the whole
 * request target where that scheme signs a path: here the query is the command. Pure, so it runs as
 * a JVM test.
 */
object ChannelAuth {
    /** The instrumentation argument carrying the secret (the host's `RESIDENT_TOKEN_ARGUMENT`). */
    const val TOKEN_ARGUMENT = "bajutsuChannelToken"

    const val SCHEME = "Bajutsu-HMAC-SHA256"
    const val ANSWER_HEADER = "X-Bajutsu-Signature"

    private const val REQUEST_VERSION = "bajutsu-request-v1"
    private const val ANSWER_VERSION = "bajutsu-answer-v1"
    private const val ALGORITHM = "HmacSHA256"

    fun requestSignature(
        token: String,
        method: String,
        target: String,
        nonce: String,
        body: ByteArray,
    ): String = mac(token, listOf(REQUEST_VERSION, method, target, nonce, sha256Hex(body)))

    fun answerSignature(token: String, nonce: String, status: Int, body: ByteArray): String =
        mac(token, listOf(ANSWER_VERSION, nonce, status.toString(), sha256Hex(body)))

    /**
     * The nonce of a request the holder of [token] signed, or null for any other request.
     *
     * Null covers an absent header, a malformed one and a wrong signature alike: the caller refuses
     * all three the same way, so nothing it answers tells them apart.
     */
    fun signedNonce(
        token: String,
        method: String,
        target: String,
        body: ByteArray,
        authorization: String?,
    ): String? {
        val (nonce, presented) = parse(authorization) ?: return null
        val expected = requestSignature(token, method, target, nonce, body)
        // `MessageDigest.isEqual` takes the same time wherever the two differ, so the reply time
        // cannot be used to find a signature one byte at a time.
        val same = MessageDigest.isEqual(
            expected.toByteArray(StandardCharsets.UTF_8),
            presented.toByteArray(StandardCharsets.UTF_8),
        )
        return if (same) nonce else null
    }

    /**
     * The `(nonce, signature)` of a signed `Authorization` value, or null when malformed.
     *
     * Strict, like the host's parser: a value that omits, repeats or adds a parameter is refused.
     */
    fun parse(authorization: String?): Pair<String, String>? {
        val value = authorization?.trim() ?: return null
        if (value.substringBefore(' ') != SCHEME) return null
        val params = HashMap<String, String>()
        for (part in value.substringAfter(' ', "").split(',')) {
            val trimmed = part.trim()
            val key = trimmed.substringBefore('=')
            val parameter = trimmed.substringAfter('=', "")
            if (parameter.isEmpty() || params.put(key, parameter) != null) return null
        }
        if (params.keys != setOf("nonce", "signature")) return null
        return Pair(params.getValue("nonce"), params.getValue("signature"))
    }

    private fun mac(token: String, lines: List<String>): String {
        val mac = Mac.getInstance(ALGORITHM)
        mac.init(SecretKeySpec(token.toByteArray(StandardCharsets.UTF_8), ALGORITHM))
        val digest = mac.doFinal(lines.joinToString("\n").toByteArray(StandardCharsets.UTF_8))
        return Base64.getUrlEncoder().withoutPadding().encodeToString(digest)
    }

    private fun sha256Hex(body: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(body).joinToString("") { "%02x".format(it) }
}
