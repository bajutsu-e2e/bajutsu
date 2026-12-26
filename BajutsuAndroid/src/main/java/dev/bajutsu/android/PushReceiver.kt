package dev.bajutsu.android

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Base64
import androidx.core.app.NotificationChannelCompat
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import org.json.JSONObject

/**
 * A push notification bajutsu delivered to the app (BE-0498), mapped on the host from the
 * scenario's APNs-shaped payload.
 *
 * [title] and [body] come from `aps.alert`; both are null for a payload with no alert, such as a
 * silent push. [data] holds every top-level payload key other than `aps`, as a string-to-string map
 * like an FCM message's data map: a string value as-is, any other value as its JSON text.
 */
data class BajutsuPush(
    val title: String?,
    val body: String?,
    val data: Map<String, String>,
)

/**
 * The app's own handling of a pushed notification, registered with [Bajutsu.startPush].
 *
 * Called on the main thread from the receiver's `onReceive`, so it must return promptly, like any
 * broadcast receiver. An app that uses FCM can build a `RemoteMessage` from the [BajutsuPush] here and
 * call its own `onMessageReceived`, which keeps Firebase out of this library. A thrown exception
 * fails the `push` step with the exception's message, which bajutsu writes into the run's report
 * verbatim, so the message must not include the payload: it may carry substituted secrets.
 */
fun interface BajutsuPushHandler {
    /** Handle [push] the way the app handles a real one; a throw fails the `push` step. */
    fun onPush(push: BajutsuPush)
}

/**
 * Handles bajutsu's ordered push broadcast from the app process (BE-0498).
 *
 * The `title`, `body`, and `data` extras travel base64-encoded (a shell-safe alphabet, so the sending
 * `adb shell` argv needs no quoting); `data` decodes to a JSON object. With a [handler] the receiver
 * calls it and does nothing else; without one it posts a local notification, whose tap opens the
 * app's launch intent with each `data` entry as a string extra. The result code tells bajutsu what
 * happened; an untouched code (`0`) reads as "no receiver".
 */
class PushReceiver(
    private val handler: BajutsuPushHandler?,
) : BroadcastReceiver() {
    override fun onReceive(
        context: Context,
        intent: Intent,
    ) {
        // The receiver is exported, so any local app can send garbage; a decode failure must not
        // crash the app under test. bajutsu always sends valid extras, so leaving the result unset
        // here only affects malformed third-party input.
        val push = runCatching { decode(intent) }.getOrNull() ?: return
        if (handler != null) {
            val failure = failureOf(handler, push)
            if (failure == null) {
                resultCode = Bajutsu.RESULT_OK
            } else {
                resultCode = Bajutsu.RESULT_PUSH_FAILED
                resultData = encode(failure.message ?: failure.javaClass.name)
            }
        } else {
            resultCode = notify(context, push)
        }
    }

    // What `handler` threw, if anything. `runCatching` for its Throwable: a test handler's `TODO()` or
    // `assert` throws an Error, which must come back as the handler's failure, not crash the app as
    // "no receiver".
    private fun failureOf(
        handler: BajutsuPushHandler,
        push: BajutsuPush,
    ): Throwable? = runCatching { handler.onPush(push) }.exceptionOrNull()

    private fun notify(
        context: Context,
        push: BajutsuPush,
    ): Int {
        // Nothing to show: a silent push succeeds without a notification, so it needs no permission.
        if (push.title == null && push.body == null) return Bajutsu.RESULT_OK
        val manager = NotificationManagerCompat.from(context)
        // Covers the POST_NOTIFICATIONS runtime permission on API 33+ and a user who turned the app's
        // notifications off on an older level.
        if (!manager.areNotificationsEnabled()) return Bajutsu.RESULT_NO_NOTIFICATION_PERMISSION
        manager.createNotificationChannel(
            NotificationChannelCompat
                .Builder(CHANNEL_ID, NotificationManagerCompat.IMPORTANCE_DEFAULT)
                .setName(CHANNEL_ID)
                .build(),
        )
        val id = nextPushId(persistedIds(context))
        val builder =
            NotificationCompat
                .Builder(context, CHANNEL_ID)
                .setSmallIcon(smallIcon(context))
                .setAutoCancel(true)
        push.title?.let(builder::setContentTitle)
        push.body?.let(builder::setContentText)
        contentIntent(context, push, id)?.let(builder::setContentIntent)
        return try {
            post(manager, id, builder)
            Bajutsu.RESULT_OK
        } catch (_: SecurityException) {
            // The permission was revoked between the check and the post.
            Bajutsu.RESULT_NO_NOTIFICATION_PERMISSION
        }
    }

    @SuppressLint("MissingPermission") // checked by areNotificationsEnabled(); a race is caught above
    private fun post(manager: NotificationManagerCompat, id: Int, builder: NotificationCompat.Builder) {
        // Tagged, so these ids cannot replace a notification the app posts itself under the same number.
        manager.notify(NOTIFICATION_TAG, id, builder.build())
    }

    private fun contentIntent(
        context: Context,
        push: BajutsuPush,
        id: Int,
    ): PendingIntent? {
        val launch = context.packageManager.getLaunchIntentForPackage(context.packageName) ?: return null
        for ((key, value) in push.data) launch.putExtra(key, value)
        // One request code per notification, so two posted pushes keep their own extras. Request codes
        // are package-wide, so the offset keeps clear of the low numbers an app picks for its own. The
        // intent stays the plain launch intent: a different identity would make a tap stack a second
        // launcher activity on a running task.
        return PendingIntent.getActivity(
            context,
            REQUEST_CODE_BASE + id,
            launch,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
    }

    @SuppressLint("ApplySharedPref") // the app may be killed right after the push, losing an async write
    private fun persistedIds(context: Context): PushIdStore {
        val preferences = context.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
        return object : PushIdStore {
            override var lastId: Int
                get() = preferences.getInt(LAST_ID, 0)
                set(value) {
                    preferences.edit().putInt(LAST_ID, value).commit()
                }
        }
    }

    private fun smallIcon(context: Context): Int =
        context.applicationInfo.icon.takeIf { it != 0 } ?: android.R.drawable.ic_dialog_info

    private fun decode(intent: Intent): BajutsuPush {
        val title = intent.getStringExtra("title")?.let(::decodeText)
        val body = intent.getStringExtra("body")?.let(::decodeText)
        val data = mutableMapOf<String, String>()
        intent.getStringExtra("data")?.let { b64 ->
            val json = JSONObject(decodeText(b64))
            for (key in json.keys()) data[key] = json.getString(key)
        }
        return BajutsuPush(title, body, data)
    }

    private fun encode(text: String): String = Base64.encodeToString(text.toByteArray(Charsets.UTF_8), Base64.NO_WRAP)

    private fun decodeText(b64: String): String = String(Base64.decode(b64, Base64.NO_WRAP), Charsets.UTF_8)

    private companion object {
        const val CHANNEL_ID = "bajutsu"
        const val NOTIFICATION_TAG = "dev.bajutsu.push"
        const val PREFERENCES = "dev.bajutsu.push"
        const val LAST_ID = "lastId"
        const val REQUEST_CODE_BASE = 0x42410000
    }
}
