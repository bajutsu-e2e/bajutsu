package dev.bajutsu.android.server

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SettleLoopTest {
    // Records what the loop asked for, in order, and runs out after `idleWaits` idle waits.
    private class FakeBudget(
        private val idleWaits: Int = Int.MAX_VALUE,
        private val drops: Boolean = true,
    ) : SettleBudget {
        val calls = mutableListOf<String>()
        val notes = mutableListOf<String>()
        private var waited = 0

        override fun spent(): Boolean = waited >= idleWaits

        override fun awaitIdle() {
            waited++
            calls.add("idle")
        }

        override fun capDumpWaits() {
            calls.add("cap")
        }

        override fun dropCache(): Boolean {
            calls.add("clear")
            return drops
        }

        override fun lap(stage: String) {
            calls.add(stage)
        }

        override fun note(message: String) {
            notes.add(message)
        }
    }

    private fun reads(vararg values: String): () -> String {
        val remaining = ArrayDeque(values.toList())
        return { remaining.removeFirst() }
    }

    @Test
    fun twoAgreeingReadsCloseTheSettle() {
        val budget = FakeBudget()
        val result = settled(budget, "tree", reads("a", "a"), { a, b -> a == b })
        assertEquals(Settle("a", closed = true, before = "a"), result)
        assertEquals(listOf("cap", "dump", "idle", "clear", "drop", "cap", "dump"), budget.calls)
        assertTrue(budget.notes.isEmpty())
    }

    @Test
    fun failedDropIsRecorded() {
        val budget = FakeBudget(drops = false)
        settled(budget, "tree", reads("a", "a"), { a, b -> a == b })
        assertEquals(listOf("cap", "dump", "idle", "clear", "dropFailed", "cap", "dump"), budget.calls)
    }

    @Test
    fun neverAgreeingStopsAtCap() {
        val budget = FakeBudget()
        val result = settled(budget, "tree", reads("a", "b", "c", "d"), { a, b -> a == b })
        assertEquals(Settle("d", closed = false, before = "c"), result)
        assertEquals(listOf("tree did not settle after $SETTLE_DUMPS dumps"), budget.notes)
    }

    @Test
    fun steadyPairStillRedumps() {
        val result =
            settled(FakeBudget(), "tree", reads("a1", "a2", "a3", "a4"), { a, b -> a == b }) { a, b ->
                a[0] == b[0]
            }
        assertEquals(Settle("a4", closed = true, before = "a3"), result)
    }

    @Test
    fun spentBudgetAnswersLastRead() {
        val before = FakeBudget(idleWaits = 0)
        val first = settled(before, "tree", reads("a"), { a, b -> a == b })
        assertFalse(first.closed)
        assertNull(first.before)
        assertEquals(listOf("tree stopped settling when its wait budget ran out"), before.notes)

        val after = FakeBudget(idleWaits = 1)
        assertEquals(
            Settle("b", closed = false, before = "a"),
            settled(after, "tree", reads("a", "b"), { a, b -> a == b }),
        )
    }
}
