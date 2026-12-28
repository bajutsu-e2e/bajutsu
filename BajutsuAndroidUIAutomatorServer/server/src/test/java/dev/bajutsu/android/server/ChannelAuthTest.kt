package dev.bajutsu.android.server

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

// The fixed vectors are the ones `tests/test_adb_resident_auth.py` checks on the host, so the two
// sides are pinned to the same bytes; regenerate both only with a deliberate scheme change.
class ChannelAuthTest {
    private val token = "fixture"
    private val nonce = "AAECAwQFBgcICQoLDA0ODw"
    private val otherNonce = "EBESExQVFhcYGRobHB0eHw"
    private val target = "/act?kind=tap&index=0"
    private val signature = "kovT50WXk5q7YBPBUbtyIWuwRvomqeaW0voSCyF2WQM"

    private fun header(
        nonce: String = this.nonce,
        signature: String = this.signature,
    ) = "${ChannelAuth.SCHEME} nonce=$nonce, signature=$signature"

    private fun nonceOf(
        authorization: String?,
        token: String = this.token,
        method: String = "POST",
        target: String = this.target,
        body: String = "",
    ) = ChannelAuth.signedNonce(token, method, target, body.toByteArray(), authorization)

    @Test
    fun wireNamesMatchTheHost() {
        // The host carries these same literals (`_hmac_auth.py`, `adb.RESIDENT_TOKEN_ARGUMENT`);
        // pinned here because a rename on this side breaks nothing a gate runs.
        assertEquals("Bajutsu-HMAC-SHA256", ChannelAuth.SCHEME)
        assertEquals("X-Bajutsu-Signature", ChannelAuth.ANSWER_HEADER)
        assertEquals("bajutsuChannelToken", ChannelAuth.TOKEN_ARGUMENT)
    }

    @Test
    fun requestSignsWholeTargetAndBody() {
        assertEquals(signature, ChannelAuth.requestSignature(token, "POST", target, nonce, ByteArray(0)))
        assertEquals(
            "7ndkORkUkv8fkr3V8Vk0aVZDMhaPAtrIHSjUCqHFL4E",
            ChannelAuth.requestSignature(
                token,
                "POST",
                "/type?budgetMs=3500",
                otherNonce,
                "aGVsbG8=".toByteArray(),
            ),
        )
    }

    @Test
    fun answerSignsNonceStatusAndBody() {
        assertEquals(
            "P8iLMCAe_Q2IP1eFKqVJNTfDnAhB-aMhIaKD8KMyLIo",
            ChannelAuth.answerSignature(token, nonce, 200, "<hierarchy/>".toByteArray()),
        )
        assertEquals(
            "EiMhjaLhYlTnkzKaeVa_bYUpawk15HL_lRzHH2LN_cs",
            ChannelAuth.answerSignature(token, otherNonce, 401, "unauthenticated\n".toByteArray()),
        )
    }

    @Test
    fun aSignedRequestYieldsItsNonce() {
        assertEquals(nonce, nonceOf(header()))
    }

    @Test
    fun missingCredentialIsRefused() {
        assertNull(nonceOf(null))
        assertNull(nonceOf(""))
    }

    @Test
    fun anotherSecretIsRefused() {
        assertNull(nonceOf(header(), token = "another"))
    }

    @Test
    fun signatureCoversOneRequestOnly() {
        assertNull(nonceOf(header(), target = "/act?kind=tap&index=1"))
        assertNull(nonceOf(header(), method = "GET"))
        assertNull(nonceOf(header(), body = "x"))
        assertNull(nonceOf(header(nonce = otherNonce)))
    }

    @Test
    fun aMalformedCredentialIsRefused() {
        assertNull(nonceOf("Bearer $token"))
        assertNull(nonceOf("${ChannelAuth.SCHEME} nonce=$nonce"))
        assertNull(nonceOf("${ChannelAuth.SCHEME} nonce=$nonce, nonce=$nonce, signature=$signature"))
        assertNull(nonceOf("${header()}, extra=1"))
        assertNull(nonceOf("${ChannelAuth.SCHEME} nonce=, signature=$signature"))
        assertNull(nonceOf(header(signature = signature.dropLast(1))))
    }
}
