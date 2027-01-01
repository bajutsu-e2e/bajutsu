package dev.bajutsu.android.server

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayOutputStream

class RequestParamsTest {
    private fun request(query: String) = Request("GET", "/x?$query", null, "")

    private fun refusalOf(block: () -> Unit): String {
        val refusal = assertThrows(Refusal::class.java) { block() }
        val out = ByteArrayOutputStream()
        refusal.answer.writeTo(out, "token", null)
        return out.toString("UTF-8")
    }

    @Test
    fun requiredIntIsNeverDefaulted() {
        assertEquals(-3, request("x=-3").requiredInt("x"))
        for (query in listOf("", "x=", "x=a", "x=1.5")) {
            assertTrue(refusalOf { request(query).requiredInt("x") }.endsWith("\nno usable x\n"))
        }
    }

    @Test
    fun positiveValuesRefuseZero() {
        assertEquals(2, request("n=2").positiveInt("n"))
        assertEquals(5_000_000_000L, request("n=5000000000").positiveLong("n"))
        for (query in listOf("", "n=0", "n=-1", "n=a")) {
            val intRefusal = refusalOf { request(query).positiveInt("n") }
            assertTrue(intRefusal.startsWith("HTTP/1.1 400 Bad Request\r\n"))
            assertTrue(intRefusal.endsWith("no usable n\n"))
            assertTrue(refusalOf { request(query).positiveLong("n") }.endsWith("no usable n\n"))
        }
    }

    @Test
    fun sinceIsNullWhenUnusable() {
        assertEquals(12.5, request("since=12.5").since()!!, 0.0)
        assertNull(request("since=soon").since())
        assertNull(request("").since())
    }

    @Test
    fun theBudgetIsClampedAndDefaulted() {
        assertEquals(250L, request("budgetMs=250").budgetMs())
        assertEquals(0L, request("budgetMs=-1").budgetMs())
        assertEquals(DEFAULT_WAIT_BUDGET_MS, request("budgetMs=999999").budgetMs())
        assertEquals(DEFAULT_WAIT_BUDGET_MS, request("budgetMs=x").budgetMs())
        assertEquals(DEFAULT_WAIT_BUDGET_MS, request("").budgetMs())
    }

    @Test
    fun onlyTheExactValueChangesAFlag() {
        assertEquals(0L, request("idle=0").idleCapMs())
        assertEquals(IDLE_WAIT_MS, request("idle=00").idleCapMs())
        assertEquals(IDLE_WAIT_MS, request("").idleCapMs())
        assertTrue(request("read=traverse").readsByTraversal())
        assertFalse(request("read=dump").readsByTraversal())
        assertFalse(request("tree=0").wantsTree())
        assertTrue(request("tree=false").wantsTree())
        assertTrue(request("").wantsTree())
    }

    @Test
    fun longPressHasADefault() {
        assertEquals(1200, request("durationMs=1200").longPressMs())
        assertEquals(700, request("durationMs=long").longPressMs())
        assertEquals(700, request("").longPressMs())
    }
}
