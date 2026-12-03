package __PACKAGE__

import android.app.Activity
import android.app.PendingIntent
import android.app.PictureInPictureParams
import android.app.RemoteAction
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.graphics.drawable.Icon
import android.os.Build
import android.util.Log
import android.util.Rational
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodChannel

/**
 * Picture-in-picture and background playback for the built-in player.
 *
 * The Dart side (scripts/tools/player_android.dart) reports the current
 * player's state over the "iwaratool/playback" channel; this keeps the
 * picture-in-picture parameters and the playback service in step with it and
 * sends the commands of the picture-in-picture buttons and the notification
 * back.
 */
class PlaybackBridge(private val activity: Activity) {
    companion object {
        private const val TAG = "IwaraPlayback"
        const val EXTRA_COMMAND = "command"
        private const val EXTRA_TOKEN = "token"

        // Only this process's own PendingIntents carry it: before Android 13 a receiver
        // registered at run time cannot be closed to other apps' broadcasts.
        private val token = java.util.UUID.randomUUID().toString()

        fun isOwn(intent: Intent): Boolean = intent.getStringExtra(EXTRA_TOKEN) == token

        fun action(context: Context) = "${context.packageName}.PLAYBACK"

        /** A broadcast the receiver below turns into a command for the player. */
        fun commandIntent(context: Context, command: String, code: Int): PendingIntent =
            PendingIntent.getBroadcast(
                context,
                code,
                Intent(action(context))
                    .setPackage(context.packageName)
                    .putExtra(EXTRA_COMMAND, command)
                    .putExtra(EXTRA_TOKEN, token),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )

        /** The command words in the system language (English, Chinese, Japanese). */
        fun text(english: String, chinese: String, japanese: String): String =
            when (java.util.Locale.getDefault().language) {
                "zh" -> chinese
                "ja" -> japanese
                else -> english
            }
    }

    var stopped = false
    private var channel: MethodChannel? = null
    private var receiver: BroadcastReceiver? = null
    private var inPip = false
    private var active = false
    private var playing = false
    private var title = ""
    private var background = false
    private var autoPip = false
    private var width = 0
    private var height = 0

    fun attach(messenger: BinaryMessenger) {
        channel = MethodChannel(messenger, "iwaratool/playback").also {
            it.setMethodCallHandler { call, result ->
                when (call.method) {
                    "update" -> {
                        update(call.arguments as? Map<*, *> ?: emptyMap<Any, Any>())
                        result.success(null)
                    }
                    "enterPip" -> result.success(enterPip())
                    else -> result.notImplemented()
                }
            }
        }
        if (receiver != null) return
        val commands = object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) {
                if (!isOwn(intent)) return
                val command = intent.getStringExtra(EXTRA_COMMAND) ?: return
                if (command == "stop") {
                    active = false
                    PlaybackService.stop(activity)
                }
                channel?.invokeMethod("command", command)
            }
        }
        val filter = IntentFilter(action(activity))
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            activity.registerReceiver(commands, filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            @Suppress("UnspecifiedRegisterReceiverFlag")
            activity.registerReceiver(commands, filter)
        }
        receiver = commands
    }

    fun detach() {
        receiver?.let {
            try {
                activity.unregisterReceiver(it)
            } catch (error: IllegalArgumentException) {
                Log.w(TAG, "Receiver was not registered", error)
            }
        }
        receiver = null
        channel?.setMethodCallHandler(null)
        channel = null
        PlaybackService.stop(activity)
    }

    private fun update(args: Map<*, *>) {
        active = args["active"] == true
        playing = args["playing"] == true
        title = args["title"] as? String ?: ""
        background = args["background"] == true
        autoPip = args["autoPip"] == true
        width = (args["width"] as? Number)?.toInt() ?: 0
        height = (args["height"] as? Number)?.toInt() ?: 0
        applyParams()
        if (active && background && (playing || PlaybackService.wanted)) {
            PlaybackService.show(activity, title, playing)
        } else {
            PlaybackService.stop(activity)
        }
    }

    private fun pipSupported(): Boolean =
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.O &&
            activity.packageManager.hasSystemFeature(PackageManager.FEATURE_PICTURE_IN_PICTURE)

    @android.annotation.TargetApi(Build.VERSION_CODES.O)
    private fun remote(command: String, icon: Int, label: String, code: Int): RemoteAction =
        RemoteAction(Icon.createWithResource("android", icon), label, label, commandIntent(activity, command, code))

    private fun params(): PictureInPictureParams? {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O || !pipSupported()) return null
        val builder = PictureInPictureParams.Builder()
        if (width > 0 && height > 0) {
            // The system refuses ratios beyond 2.39:1 either way.
            val ratio = (width.toDouble() / height).coerceIn(1 / 2.38, 2.38)
            builder.setAspectRatio(Rational((ratio * 1000).toInt(), 1000))
        }
        builder.setActions(
            listOf(
                remote("rewind", android.R.drawable.ic_media_rew, text("Back 10 seconds", "后退 10 秒", "10 秒戻る"), 11),
                if (playing) {
                    remote("pause", android.R.drawable.ic_media_pause, text("Pause", "暂停", "一時停止"), 12)
                } else {
                    remote("play", android.R.drawable.ic_media_play, text("Play", "播放", "再生"), 12)
                },
                remote("forward", android.R.drawable.ic_media_ff, text("Forward 10 seconds", "前进 10 秒", "10 秒進む"), 13),
            ),
        )
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            builder.setAutoEnterEnabled(active && autoPip && playing)
            builder.setSeamlessResizeEnabled(false)
        }
        return builder.build()
    }

    private fun applyParams() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val params = params() ?: return
        try {
            activity.setPictureInPictureParams(params)
        } catch (error: RuntimeException) {
            Log.w(TAG, "Picture-in-picture parameters refused", error)
        }
    }

    private fun enterPip(): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return false
        val params = params() ?: return false
        return try {
            activity.enterPictureInPictureMode(params)
        } catch (error: RuntimeException) {
            Log.w(TAG, "Entering picture-in-picture failed", error)
            false
        }
    }

    /** Before Android 12 the activity enters picture-in-picture itself when the user leaves. */
    fun onUserLeaveHint() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S && active && autoPip && playing && !inPip) {
            enterPip()
        }
    }

    fun onPictureInPictureModeChanged(active: Boolean) {
        // Leaving picture-in-picture while stopped means its window was closed, not expanded.
        val dismissed = inPip && !active && stopped
        inPip = active
        channel?.invokeMethod("pip", mapOf("active" to active, "dismissed" to dismissed))
    }
}
