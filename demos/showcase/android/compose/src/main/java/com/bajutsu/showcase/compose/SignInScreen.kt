package com.bajutsu.showcase.compose

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.password
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp

// BE-0548: the sign-in screen (SPEC §5.4), mirroring the iOS SignInView, reached only under the
// SHOWCASE_SIGNIN launch env. On Android it carries no AutoFill apparatus; it exists so a 7-bit `type`
// step has a real password field to land in. `signin.passwordLength` mirrors how many characters the
// masked field holds, since its value reads back as dots and a scenario still needs a machine check.
@Composable
fun SignInScreen() {
    var username by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var signedIn by remember { mutableStateOf(false) }
    val state = if (signedIn) "signedIn" else "idle"

    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp)
            .enableTestTagsAsResourceId(),
        // Top-aligned and tight, not centered: the soft keyboard a `type` step leaves open shrinks the
        // screen, and a covered node is dropped from the dump (the same constraint as
        // ConformanceScreen). Every row the scenario reads, the submit button included, has to fit
        // above it. State sits first for the same reason.
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text(text = "Sign in: $state", modifier = Modifier.aid("signin.value").stateValue(state))
        if (signedIn) Text(text = "Signed in", modifier = Modifier.aid("signin.signedIn"))
        OutlinedTextField(
            value = username,
            onValueChange = { username = it },
            label = { Text("Username") },
            singleLine = true,
            // Ascii keeps the IME from rewriting typed Latin text, as the Views field's
            // no-suggestions flag does and as SearchScreen's field does.
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Ascii),
            modifier = Modifier.aid("signin.username"),
        )
        OutlinedTextField(
            value = password,
            onValueChange = { password = it },
            label = { Text("Password") },
            singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
            // `password()` puts `password="true"` on the node, as ConformanceScreen's secure field does.
            modifier = Modifier.aid("signin.password").semantics { password() },
        )
        Text(
            text = "Password length: ${password.length}",
            modifier = Modifier.aid("signin.passwordLength").stateValue(password.length.toString()),
        )
        Button(onClick = { signedIn = true }, modifier = Modifier.aid("signin.submit")) {
            Text("Sign In")
        }
    }
}
