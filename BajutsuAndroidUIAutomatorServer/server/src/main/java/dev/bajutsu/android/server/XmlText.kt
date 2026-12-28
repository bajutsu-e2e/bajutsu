package dev.bajutsu.android.server

/**
 * The text rule for the hierarchy body: null is empty, and what the serializer cannot write becomes
 * a dot.
 *
 * Lives in the main source set so the JVM unit tests can reach it without a device.
 */
object XmlText {
    // Inclusive, as the 2.3.0 platform dumper's bytecode compares them; NUL is added to them.
    private val illegalRanges =
        arrayOf(
            '\u0000'..'\u0008',
            '\u000B'..'\u000C',
            '\u000E'..'\u001F',
            '\u007F'..'\u0084',
            '\u0086'..'\u009F',
            '\uFDD0'..'\uFDDF',
            '\uFFFE'..'\uFFFF',
        )

    /** [value] as the hierarchy body carries it. */
    fun safe(value: CharSequence?): String {
        if (value == null) return ""
        val clean = StringBuilder(value.length)
        var i = 0
        while (i < value.length) {
            val c = value[i]
            if (c.isHighSurrogate() && i + 1 < value.length && value[i + 1].isLowSurrogate()) {
                clean.append(c).append(value[i + 1])
                i += 2
                continue
            }
            clean.append(if (isIllegal(c)) '.' else c)
            i++
        }
        return clean.toString()
    }

    /**
     * Whether two identity tuples agree once both are under [safe]. The host's copy came from a dump
     * and the device's may be a raw node, and either dumper may have written it, so comparing under
     * one rule keeps the match independent of which characters each of them replaced.
     */
    fun sameText(
        a: List<String>,
        b: List<String>,
    ): Boolean = a.map(::safe) == b.map(::safe)

    // Lone surrogates, U+FFFE and U+FFFF are beyond the dumper's filter but not legal XML 1.0 either,
    // and a serializer that rejects one would cost the whole reply rather than one character.
    private fun isIllegal(c: Char): Boolean = c.isSurrogate() || illegalRanges.any { c in it }
}
