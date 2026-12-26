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
import android.graphics.Bitmap
import android.graphics.drawable.Icon
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Build
import android.util.Log
import android.util.Rational
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.Executors

/**
 * Picture-in-picture, background playback and the media controls for the built-in player.
 *
 * The Dart side (scripts/tools/player_android.dart) reports the current
 * player's state over the "iwaratool/playback" channel; this keeps the
 * picture-in-picture parameters and the playback service in step with it and
 * sends the commands of the picture-in-picture buttons, the notification and
 * the media session back.
 *
 * Like any media app it pauses when headphones are pulled out (or a Bluetooth
 * headset drops), when another app starts playing, and during a call (resuming
 * after it).
 */
class PlaybackBridge(private val activity: Activity) {
    companion object {
        private const val TAG = "IwaraPlayback"
        const val EXTRA_COMMAND = "command"
        private const val EXTRA_TOKEN = "token"

        // Only this process's own PendingIntents carry it: before Android 13 a receiver
        // registered at run time cannot be closed to other apps' broadcasts.
        private val token = java.util.UUID.randomUUID().toString()

        private val pictures by lazy { Executors.newSingleThreadExecutor() }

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

    /** The app is not on the screen (the activity's onStop): the floating lyrics show then. */
    var stopped = false
        set(value) {
            field = value
            showLyrics()
        }
    private val overlay = LyricsOverlay(activity) { name -> command(name) }
    private var lyrics = ""
    /** Stopped from the notification: the player only pauses, so the lyrics stay away until it plays again. */
    private var ended = false
    private var pausedSince = false
    private var channel: MethodChannel? = null
    private var receiver: BroadcastReceiver? = null
    private var inPip = false
    private var active = false
    private var playing = false
    private var now = NowPlaying()
    private var artworkPath = ""
    private var artwork: Bitmap? = null
    private var background = false
    private var noisy: BroadcastReceiver? = null
    private var focus: AudioFocusRequest? = null
    private var holdsFocus = false
    private var resumeOnFocus = false
    private val focusListener = AudioManager.OnAudioFocusChangeListener { change ->
        when (change) {
            AudioManager.AUDIOFOCUS_LOSS -> {
                // Another app plays now: pause for good (until the user resumes).
                resumeOnFocus = false
                holdsFocus = false
                if (playing) command("pause")
            }
            AudioManager.AUDIOFOCUS_LOSS_TRANSIENT -> {
                // A call or a voice assistant: pause and resume once it is over.
                resumeOnFocus = resumeOnFocus || playing
                if (playing) command("pause")
            }
            AudioManager.AUDIOFOCUS_GAIN -> {
                if (resumeOnFocus && active) command("play")
                resumeOnFocus = false
            }
            // AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK: the system lowers the volume by itself.
        }
    }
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
                    "overlayAllowed" -> {
                        val allowed = overlay.allowed()
                        if (!allowed && call.arguments == true) overlay.ask()
                        result.success(allowed)
                    }
                    "resetOverlay" -> {
                        overlay.resetPlace()
                        showLyrics()
                        result.success(null)
                    }
                    else -> result.notImplemented()
                }
            }
        }
        PlaybackService.commands = { name -> activity.runOnUiThread { command(name) } }
        if (receiver != null) return
        val commands = object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) {
                if (!isOwn(intent)) return
                command(intent.getStringExtra(EXTRA_COMMAND) ?: return)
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
        // Headphones pulled out: a protected system broadcast, delivered to an unexported receiver too.
        val unplugged = object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) {
                if (intent.action == AudioManager.ACTION_AUDIO_BECOMING_NOISY && playing) command("pause")
            }
        }
        val noise = IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            activity.registerReceiver(unplugged, noise, Context.RECEIVER_NOT_EXPORTED)
        } else {
            @Suppress("UnspecifiedRegisterReceiverFlag")
            activity.registerReceiver(unplugged, noise)
        }
        noisy = unplugged
    }

    /** A command from a button, the media session or the system, for the current player. */
    private fun command(command: String) {
        if (command == "stop") {
            ended = true
            pausedSince = !playing
            active = false
            resumeOnFocus = false
            PlaybackService.stop(activity)
            releaseFocus()
            showLyrics()
        }
        channel?.invokeMethod("command", command)
    }

    private fun audio(): AudioManager? = activity.getSystemService(AudioManager::class.java)

    /** Asked for when playback starts; kept while paused, so a call's end can resume it. */
    private fun requestFocus() {
        if (holdsFocus) return
        val manager = audio() ?: return
        val granted = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val request = focus ?: AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_MOVIE)
                        .build(),
                )
                .setOnAudioFocusChangeListener(focusListener)
                .build()
                .also { focus = it }
            manager.requestAudioFocus(request)
        } else {
            @Suppress("DEPRECATION")
            manager.requestAudioFocus(focusListener, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN)
        }
        holdsFocus = granted == AudioManager.AUDIOFOCUS_REQUEST_GRANTED
    }

    private fun releaseFocus() {
        if (!holdsFocus) return
        holdsFocus = false
        val manager = audio() ?: return
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            focus?.let { manager.abandonAudioFocusRequest(it) }
        } else {
            @Suppress("DEPRECATION")
            manager.abandonAudioFocus(focusListener)
        }
    }

    fun detach() {
        for (registered in listOfNotNull(receiver, noisy)) {
            try {
                activity.unregisterReceiver(registered)
            } catch (error: IllegalArgumentException) {
                Log.w(TAG, "Receiver was not registered", error)
            }
        }
        receiver = null
        noisy = null
        channel?.setMethodCallHandler(null)
        channel = null
        overlay.hide()
        active = false
        artworkPath = ""  // a cover still being read comes too late
        releaseFocus()
        PlaybackService.release(activity)
    }

    private fun update(args: Map<*, *>) {
        active = args["active"] == true
        playing = args["playing"] == true
        // Updates sent before the pause arrived still say it plays.
        if (!playing) pausedSince = true else if (pausedSince) ended = false
        background = args["background"] == true
        autoPip = args["autoPip"] == true
        width = (args["width"] as? Number)?.toInt() ?: 0
        height = (args["height"] as? Number)?.toInt() ?: 0
        lyrics = args["lyrics"] as? String ?: ""
        showLyrics()
        applyParams()
        if (playing) {
            requestFocus()
        } else if (!active) {
            resumeOnFocus = false
            releaseFocus()
        }
        loadArtwork(args["artwork"] as? String ?: "")
        now = NowPlaying(
            title = args["title"] as? String ?: "",
            subtitle = args["subtitle"] as? String ?: "",
            playing = playing,
            positionMs = (args["position"] as? Number)?.toLong() ?: 0L,
            durationMs = (args["duration"] as? Number)?.toLong() ?: 0L,
            rate = (args["rate"] as? Number)?.toFloat() ?: 1f,
            canPrevious = args["canPrevious"] == true,
            canNext = args["canNext"] == true,
            background = background,
        )
        showNow()
    }

    /** Shown for any player that plays (the media controls), kept while it is only paused. */
    private fun showNow() {
        if (active && (playing || PlaybackService.wanted)) {
            PlaybackService.show(activity, now.copy(artwork = artwork))
        } else {
            PlaybackService.stop(activity)
        }
    }

    /** The cover, read off the main thread; another file (or none) takes the last one away at once. */
    private fun loadArtwork(path: String) {
        if (path == artworkPath) return
        artworkPath = path
        artwork = null
        if (path.isEmpty()) return
        pictures.execute {
            val loaded = Artwork.load(path) ?: return@execute
            activity.runOnUiThread {
                if (path == artworkPath) {
                    artwork = loaded
                    showNow()
                }
            }
        }
    }

    private fun showLyrics() {
        if (stopped && active && !ended && !inPip && lyrics.isNotEmpty()) overlay.show(lyrics, playing) else overlay.hide()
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
