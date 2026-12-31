package dev.bajutsu.android.server

/**
 * A field's new whole value, and where its caret belongs.
 *
 * @property value The text `ACTION_SET_TEXT` hands the field.
 * @property caret The position just after the inserted text.
 */
data class TextInsertion(
    val value: String,
    val caret: Int,
)

/**
 * What typing `text` into `current` would leave: the selection replaced, or the text inserted at
 * the caret. An edge the field did not report (-1 is the platform's "no selection known") falls
 * back: an unknown start to the end of the text, so such a field appends; an unknown end to the
 * anchor, so the text goes in there.
 */
fun insertAtSelection(
    current: String,
    selectionStart: Int,
    selectionEnd: Int,
    text: String,
): TextInsertion {
    val anchor = selectionStart.takeIf { it in 0..current.length } ?: current.length
    val focus = selectionEnd.takeIf { it in 0..current.length } ?: anchor
    val from = minOf(anchor, focus)
    val value = current.substring(0, from) + text + current.substring(maxOf(anchor, focus))
    return TextInsertion(value, from + text.length)
}
