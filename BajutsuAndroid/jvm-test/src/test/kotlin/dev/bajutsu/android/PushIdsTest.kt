package dev.bajutsu.android

import kotlin.test.Test
import kotlin.test.assertNotEquals

class PushIdsTest {
    private var disk = 0

    // A process holds nothing but its view of the disk, so a new one is a restart.
    private fun process(): PushIdStore =
        object : PushIdStore {
            override var lastId: Int
                get() = disk
                set(value) {
                    disk = value
                }
        }

    @Test
    fun restartDoesNotRepeatAnId() {
        val first = nextPushId(process())
        val second = nextPushId(process())
        assertNotEquals(first, second)
    }
}
