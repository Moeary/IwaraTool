package __PACKAGE__

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.wifi.WifiManager
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.util.Log

/**
 * Keeps the app alive while a video plays in the background, with a
 * notification to pause, resume or stop it (PlaybackBridge.kt starts and
 * stops it). Without it the system freezes or ends a hidden app.
 *
 * While it plays it also holds the CPU and Wi-Fi awake: a stream comes through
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

        @Volatile
        private var running = false
        private var title = ""
        private var playing = false
        private var cpu: PowerManager.WakeLock? = null
        private var wifi: WifiManager.WifiLock? = null

        /** Awake only while playing: a paused player lets the phone sleep. */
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

        fun show(context: Context, title: String, playing: Boolean) {
            this.title = title
            this.playing = playing
            hold(context, playing)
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
            // A service still starting stops itself once it is in the foreground (onStartCommand).
            if (started) context.stopService(Intent(context, PlaybackService::class.java))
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
            val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                Notification.Builder(context, CHANNEL)
            } else {
                @Suppress("DEPRECATION")
                Notification.Builder(context).setPriority(Notification.PRIORITY_LOW)
            }
            @Suppress("DEPRECATION")
            fun button(icon: Int, label: String, command: String, code: Int) =
                Notification.Action.Builder(icon, label, PlaybackBridge.commandIntent(context, command, code)).build()
            builder
                .setSmallIcon(if (playing) android.R.drawable.ic_media_play else android.R.drawable.ic_media_pause)
                .setContentTitle(title.ifEmpty { "IwaraTool" })
                .setContentText(
                    if (playing) {
                        PlaybackBridge.text("Playing in the background", "正在后台播放", "バックグラウンドで再生中")
                    } else {
                        PlaybackBridge.text("Paused", "已暂停", "一時停止中")
                    },
                )
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setShowWhen(false)
                .setCategory(Notification.CATEGORY_TRANSPORT)
                .setVisibility(Notification.VISIBILITY_PRIVATE)
                .addAction(
                    if (playing) {
                        button(android.R.drawable.ic_media_pause, PlaybackBridge.text("Pause", "暂停", "一時停止"), "pause", 21)
                    } else {
                        button(android.R.drawable.ic_media_play, PlaybackBridge.text("Play", "播放", "再生"), "play", 21)
                    },
                )
                .addAction(
                    button(
                        android.R.drawable.ic_menu_close_clear_cancel,
                        PlaybackBridge.text("Stop", "停止", "停止"),
                        "stop",
                        22,
                    ),
                )
            open?.let { builder.setContentIntent(it) }
            // The lock screen shows no title unless the user lets it show private content.
            val lockScreen = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                Notification.Builder(context, CHANNEL)
            } else {
                @Suppress("DEPRECATION")
                Notification.Builder(context)
            }
            lockScreen
                .setSmallIcon(if (playing) android.R.drawable.ic_media_play else android.R.drawable.ic_media_pause)
                .setContentTitle("IwaraTool")
                .setContentText(
                    if (playing) {
                        PlaybackBridge.text("Playing in the background", "正在后台播放", "バックグラウンドで再生中")
                    } else {
                        PlaybackBridge.text("Paused", "已暂停", "一時停止中")
                    },
                )
            builder.setPublicVersion(lockScreen.build())
            return builder.build()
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
