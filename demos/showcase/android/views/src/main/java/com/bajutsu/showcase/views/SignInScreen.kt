package com.bajutsu.showcase.views

import android.text.Editable
import android.text.InputType
import android.text.TextWatcher
import android.view.View
import android.widget.EditText

/**
 * BE-0548: the Views realization of the sign-in screen (SPEC §5.4), mirroring the iOS SignInView.
 * Reached only when the SHOWCASE_SIGNIN launch env is set (see MainActivity), so the normal five-tab
 * app never renders it. On Android it carries no AutoFill apparatus; it exists so a 7-bit `type` step
 * has a real password field to land in. `signin_passwordLength` mirrors how many characters the
 * masked field holds, since its value reads back as dots and a scenario still needs a machine check.
 */
class SignInScreen(activity: MainActivity) {
    val root: View

    init {
        val username = EditText(activity).apply {
            hint = "Username"
            // No suggestions, so an IME cannot rewrite the typed Latin text (iOS parity).
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            maxLines = 1
        }.aid("signin_username")
        val length = activity.secondaryLabel("Password length: 0")
            .aid("signin_passwordLength").stateValue("0")
        val password = EditText(activity).apply {
            hint = "Password"
            // TYPE_TEXT_VARIATION_PASSWORD is what marks the accessibility node `password="true"`.
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            maxLines = 1
        }.aid("signin_password")
        password.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
            override fun afterTextChanged(s: Editable?) {
                val count = (s?.length ?: 0).toString()
                length.text = "Password length: $count"
                length.stateValue(count)
            }
        })
        val status = activity.secondaryLabel("Sign in: idle").aid("signin_value").stateValue("idle")
        val signedIn = activity.label("Signed in").aid("signin_signedIn").apply { visibility = View.GONE }
        val submit = activity.textButton("Sign In") {
            status.text = "Sign in: signedIn"
            status.stateValue("signedIn")
            signedIn.visibility = View.VISIBLE
        }.aid("signin_submit")

        root = activity.vstack(
            activity.header("Sign In"),
            // Beside the title, not last: the soft keyboard a `type` step leaves open shrinks the
            // screen, and state below the fields would fall out of the tree a scenario waits on.
            status,
            signedIn,
            username,
            password,
            length,
            submit,
        )
    }
}
