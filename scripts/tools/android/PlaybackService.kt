package __PACKAGE__

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.media.MediaMetadata
import android.media.session.MediaSession
import android.media.session.PlaybackState
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Bundle
import android.os.IBinder
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log

/**
 * What the current player is doing, as the notification and the system's media controls show it.
 *
 * [subtitle] is the line under the title: the subtitle line being spoken, or the work. A queue
 * ([canPrevious] / [canNext]) gets previous and next; a single video gets 10-second jumps.
 * [positionMs] was true at [at] (the system counts on from there). [artwork] is the cover.
 */
data class NowPlaying(
    val title: String = "",
    val subtitle: String = "",
    val playing: Boolean = false,
    val positionMs: Long = 0,
    val durationMs: Long = 0,
    val rate: Float = 1f,
    val canPrevious: Boolean = false,
    val canNext: Boolean = false,
    val background: Boolean = false,
    val artwork: Bitmap? = null,
    val at: Long = SystemClock.elapsedRealtime(),
)

/**
 * Keeps the app alive while it plays, with a media notification (PlaybackBridge.kt starts and
 * stops it). Without it the system freezes or ends a hidden app.
 *
 * The notification belongs to a media session, so the notification shade, the lock screen, the
 * quick settings and what a phone maker adds (a capsule or island at the camera) show the system's
 * media controls: the cover, the title, a seek bar, play / pause and previous / next (or 10-second
 * jumps). In privacy mode the app itself hands over a neutral title and no cover, so nothing is
 * held back here from the lock screen. Headset buttons reach the player through the same session.
 * Media notifications are also shown without the notification permission.
 *
 * While it plays in the background it holds the CPU and Wi-Fi awake: a stream comes through
 * the app's own loopback proxy, which stalls once a locked phone sleeps.
 */
class PlaybackService : Service() {
    companion object {
        private const val TAG = "IwaraPlayback"
        private const val CHANNEL = "playback"
        private const val NOTIFICATION = 7301

        /** A start was requested and no stop since. */
        @Volatile
        var wanted = false
            private set

        /** Where the session's commands go (``play``, ``pause``, ``next``, ``seek:<ms>`` …); set by the bridge. */
        @Volatile
        var commands: ((String) -> Unit)? = null

        @Volatile
        private var running = false
        private var now = NowPlaying()
        private var session: MediaSession? = null
        private var cpu: PowerManager.WakeLock? = null
        private var wifi: WifiManager.WifiLock? = null

        /** Awake only while playing in the background: a paused player lets the phone sleep. */
        @Synchronized
        private fun hold(context: Context, awake: Boolean) {
            try {
                if (awake) {
                    val app = context.applicationContext
                    val lock = cpu ?: app.getSystemService(PowerManager::class.java)
                        ?.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "IwaraTool:playback")
                        ?.also { it.setReferenceCounted(false); cpu = it }
                    // Released when playback pauses or stops (hold(false)), so no timeout.
                    @Suppress("WakelockTimeout")
                    lock?.let { if (!it.isHeld) it.acquire() }
                    @Suppress("DEPRECATION")
                    val network = wifi ?: (app.getSystemService(Context.WIFI_SERVICE) as? WifiManager)
                        ?.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "IwaraTool:playback")
                        ?.also { it.setReferenceCounted(false); wifi = it }
                    network?.let { if (!it.isHeld) it.acquire() }
                } else {
                    cpu?.takeIf { it.isHeld }?.release()
                    wifi?.takeIf { it.isHeld }?.release()
                }
            } catch (error: RuntimeException) {
                Log.w(TAG, "Changing the playback wake lock failed", error)
            }
        }

        private fun send(command: String) {
            commands?.invoke(command)
        }

        private fun session(context: Context): MediaSession {
            session?.let { return it }
            val created = MediaSession(context.applicationContext, "IwaraTool")
            created.setCallback(object : MediaSession.Callback() {
                override fun onPlay() = send("play")
                override fun onPause() = send("pause")
                override fun onStop() = send("stop")
                override fun onSkipToNext() = send("next")
                override fun onSkipToPrevious() = send("previous")
                override fun onFastForward() = send("forward")
                override fun onRewind() = send("rewind")
                override fun onSeekTo(pos: Long) = send("seek:${pos.coerceAtLeast(0)}")
                override fun onCustomAction(action: String, extras: Bundle?) = send(action)
            })
            context.packageManager.getLaunchIntentForPackage(context.packageName)?.let {
                it.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT)
                created.setSessionActivity(
                    PendingIntent.getActivity(context, 10, it, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT),
                )
            }
            session = created
            return created
        }

        /** The session's title, length, position and buttons (the system draws its controls from these). */
        private fun publish(context: Context) {
            val media = session(context)
            try {
                val title = now.title.ifEmpty { "IwaraTool" }
                media.setMetadata(
                    MediaMetadata.Builder()
                        .putString(MediaMetadata.METADATA_KEY_TITLE, title)
                        .putString(MediaMetadata.METADATA_KEY_DISPLAY_TITLE, title)
                        .putString(MediaMetadata.METADATA_KEY_ARTIST, now.subtitle)
                        .putString(MediaMetadata.METADATA_KEY_DISPLAY_SUBTITLE, now.subtitle)
                        .putLong(MediaMetadata.METADATA_KEY_DURATION, if (now.durationMs > 0) now.durationMs else -1L)
                        .also { data -> now.artwork?.let { data.putBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART, it) } }
                        .build(),
                )
                var actions = PlaybackState.ACTION_PLAY or PlaybackState.ACTION_PAUSE or
                    PlaybackState.ACTION_PLAY_PAUSE or PlaybackState.ACTION_STOP or
                    PlaybackState.ACTION_FAST_FORWARD or PlaybackState.ACTION_REWIND
                if (now.durationMs > 0) actions = actions or PlaybackState.ACTION_SEEK_TO
                if (now.canPrevious) actions = actions or PlaybackState.ACTION_SKIP_TO_PREVIOUS
                if (now.canNext) actions = actions or PlaybackState.ACTION_SKIP_TO_NEXT
                val state = PlaybackState.Builder()
                    .setActions(actions)
                    .setState(
                        if (now.playing) PlaybackState.STATE_PLAYING else PlaybackState.STATE_PAUSED,
                        now.positionMs.coerceAtLeast(0),
                        if (now.playing) now.rate else 0f,
                        now.at,
                    )
                // Android 13+ fills the slots of missing previous / next buttons with these.
                if (!now.canPrevious) {
                    state.addCustomAction(PlaybackState.CustomAction.Builder(
                        "rewind", PlaybackBridge.text("Back 10 seconds", "后退 10 秒", "10 秒戻る"),
                        android.R.drawable.ic_media_rew).build())
                }
                if (!now.canNext) {
                    state.addCustomAction(PlaybackState.CustomAction.Builder(
                        "forward", PlaybackBridge.text("Forward 10 seconds", "前进 10 秒", "10 秒進む"),
                        android.R.drawable.ic_media_ff).build())
                }
                state.addCustomAction(PlaybackState.CustomAction.Builder(
                    "stop", PlaybackBridge.text("Stop", "停止", "停止"),
                    android.R.drawable.ic_menu_close_clear_cancel).build())
                media.setPlaybackState(state.build())
                media.isActive = true
            } catch (error: RuntimeException) {
                Log.w(TAG, "Updating the media session failed", error)
            }
        }

        fun show(context: Context, playing: NowPlaying) {
            now = playing
            hold(context, playing.playing && playing.background)
            publish(context)
            if (running) {
                try {
                    context.getSystemService(NotificationManager::class.java)?.notify(NOTIFICATION, build(context))
                } catch (error: RuntimeException) {
                    Log.w(TAG, "Updating the playback notification failed", error)
                }
                return
            }
            if (wanted) return
            wanted = true
            try {
                val intent = Intent(context, PlaybackService::class.java)
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    context.startForegroundService(intent)
                } else {
                    context.startService(intent)
                }
            } catch (error: RuntimeException) {
                // Android 12+ refuses to start one while the app is in the background.
                wanted = false
                hold(context, false)  // no service will be there to release them
                Log.w(TAG, "Starting background playback failed", error)
            }
        }

        fun stop(context: Context) {
            val started = running
            wanted = false
            hold(context, false)
            session?.let {
                try {
                    it.setPlaybackState(PlaybackState.Builder().setState(PlaybackState.STATE_STOPPED, 0, 0f).build())
                    it.isActive = false
                } catch (error: RuntimeException) {
                    Log.w(TAG, "Stopping the media session failed", error)
                }
            }
            // A service still starting stops itself once it is in the foreground (onStartCommand).
            if (started) context.stopService(Intent(context, PlaybackService::class.java))
        }

        /** The activity is gone: the session goes with it. */
        fun release(context: Context) {
            stop(context)
            commands = null
            session?.release()
            session = null
        }

        private fun build(context: Context): Notification {
            val manager = context.getSystemService(NotificationManager::class.java)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && manager?.getNotificationChannel(CHANNEL) == null) {
                manager?.createNotificationChannel(
                    NotificationChannel(
                        CHANNEL,
                        PlaybackBridge.text("Playback", "播放", "再生"),
                        NotificationManager.IMPORTANCE_LOW,
                    ).apply { setShowBadge(false) },
                )
            }
            val open = context.packageManager.getLaunchIntentForPackage(context.packageName)?.let {
                it.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT)
                PendingIntent.getActivity(context, 10, it, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            }
            fun builder(): Notification.Builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                Notification.Builder(context, CHANNEL)
            } else {
                @Suppress("DEPRECATION")
                Notification.Builder(context).setPriority(Notification.PRIORITY_LOW)
            }
            @Suppress("DEPRECATION")
            fun button(icon: Int, label: String, command: String, code: Int) =
                Notification.Action.Builder(icon, label, PlaybackBridge.commandIntent(context, command, code)).build()
            val playing = now.playing
            // Before Android 13 the notification's own buttons are the controls (the first three when folded).
            val back = if (now.canPrevious) {
                button(android.R.drawable.ic_media_previous, PlaybackBridge.text("Previous", "上一首", "前へ"), "previous", 23)
            } else {
                button(android.R.drawable.ic_media_rew, PlaybackBridge.text("Back 10 seconds", "后退 10 秒", "10 秒戻る"), "rewind", 23)
            }
            val toggle = if (playing) {
                button(android.R.drawable.ic_media_pause, PlaybackBridge.text("Pause", "暂停", "一時停止"), "pause", 21)
            } else {
                button(android.R.drawable.ic_media_play, PlaybackBridge.text("Play", "播放", "再生"), "play", 21)
            }
            val ahead = if (now.canNext) {
                button(android.R.drawable.ic_media_next, PlaybackBridge.text("Next", "下一首", "次へ"), "next", 24)
            } else {
                button(android.R.drawable.ic_media_ff, PlaybackBridge.text("Forward 10 seconds", "前进 10 秒", "10 秒進む"), "forward", 24)
            }
            val stop = button(android.R.drawable.ic_menu_close_clear_cancel, PlaybackBridge.text("Stop", "停止", "停止"), "stop", 22)
            val state = if (playing) {
                PlaybackBridge.text("Playing", "正在播放", "再生中")
            } else {
                PlaybackBridge.text("Paused", "已暂停", "一時停止中")
            }
            val notification = builder()
                .setSmallIcon(if (playing) android.R.drawable.ic_media_play else android.R.drawable.ic_media_pause)
                .setContentTitle(now.title.ifEmpty { "IwaraTool" })
                .setContentText(now.subtitle.ifEmpty { state })
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setShowWhen(false)
                .setCategory(Notification.CATEGORY_TRANSPORT)
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .addAction(back)
                .addAction(toggle)
                .addAction(ahead)
                .addAction(stop)
                .setStyle(
                    Notification.MediaStyle()
                        .setMediaSession(session(context).sessionToken)
                        .setShowActionsInCompactView(0, 1, 2),
                )
            now.artwork?.let { notification.setLargeIcon(it) }
            open?.let { notification.setContentIntent(it) }
            return notification.build()
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val notification = build(this)
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(NOTIFICATION, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)
            } else {
                startForeground(NOTIFICATION, notification)
            }
        } catch (error: RuntimeException) {
            Log.w(TAG, "Background playback could not enter the foreground", error)
            wanted = false
            stopSelf()
            return START_NOT_STICKY
        }
        running = true
        if (!wanted) stopSelf()  // stopped while it was starting
        return START_NOT_STICKY
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        wanted = false
        stopSelf()
        super.onTaskRemoved(rootIntent)
    }

    override fun onDestroy() {
        running = false
        hold(this, false)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
            stopForeground(STOP_FOREGROUND_REMOVE)
        } else {
            @Suppress("DEPRECATION")
            stopForeground(true)
        }
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
