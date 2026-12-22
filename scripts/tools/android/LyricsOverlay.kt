package __PACKAGE__

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.hardware.input.InputManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.text.TextUtils
import android.util.DisplayMetrics
import android.util.Log
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.WindowManager
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONException
import org.json.JSONObject
import kotlin.math.hypot

/**
 * The line spoken, over other apps, while the audio queue plays in the background.
 *
 * PlaybackBridge.kt gives it what the page set (``PlayerVideo.floating_lyrics``) and shows it only
 * while the app itself is not on the screen. It is as wide as its line. Dragging moves it anywhere on the
 * screen; the place kept is the middle of the line, as a part of the screen, so lines of another length
 * and a turned screen keep it. A tap shows previous / play / next, lock and close; while it is locked,
 * touches go to the app behind it.
 */
class LyricsOverlay(private val activity: Activity, private val command: (String) -> Unit) {
    companion object {
        private const val TAG = "IwaraLyrics"
        private const val PLACE_X = "middle_x" // from the middle of the screen, -0.5 … 0.5
        private const val PLACE_Y = "top_y" // from the top, 0 … 1
        private const val WIDEST = 0.84f // of the screen: a long line can still be moved sideways
    }

    // Lazy: the activity makes this in its constructor, before it has a context to ask.
    private val windows by lazy { activity.getSystemService(Context.WINDOW_SERVICE) as WindowManager }
    private val places by lazy { activity.getSharedPreferences("floating_lyrics", Context.MODE_PRIVATE) }
    private val density by lazy { activity.resources.displayMetrics.density }
    // The application's resources follow a turned screen while the activity is stopped; its own do not.
    private val screen: DisplayMetrics
        get() = activity.applicationContext.resources.displayMetrics
    private var root: LinearLayout? = null
    private lateinit var line: TextView
    private lateinit var following: TextView
    private lateinit var tools: LinearLayout
    private lateinit var play: ImageButton
    private var params: WindowManager.LayoutParams? = null

    private fun dp(value: Int): Int = (value * density).toInt()

    fun allowed(): Boolean = Settings.canDrawOverlays(activity)

    /** The system's page with this app's "display over other apps" switch. */
    fun ask() {
        try {
            activity.startActivity(
                Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:${activity.packageName}")),
            )
        } catch (error: RuntimeException) {
            Log.w(TAG, "No overlay permission page", error)
        }
    }

    /** Draws [content] (JSON: text, next, size, color, locked). */
    fun show(content: String, playing: Boolean) {
        val data = try {
            JSONObject(content)
        } catch (error: JSONException) {
            hide()
            return
        }
        if (!allowed()) {
            hide()
            return
        }
        val view = root ?: build()
        val size = data.optDouble("size", 18.0).toFloat()
        val color = try {
            Color.parseColor(data.optString("color", "#FFFFFF"))
        } catch (error: IllegalArgumentException) {
            Color.WHITE
        }
        line.text = data.optString("text")
        line.textSize = size
        line.setTextColor(color)
        following.text = data.optString("next")
        following.textSize = size * 0.7f
        following.setTextColor(color)
        following.visibility = if (following.text.isEmpty()) View.GONE else View.VISIBLE
        play.setImageResource(if (playing) android.R.drawable.ic_media_pause else android.R.drawable.ic_media_play)
        play.contentDescription =
            if (playing) PlaybackBridge.text("Pause", "暂停", "一時停止") else PlaybackBridge.text("Play", "播放", "再生")
        val locked = data.optBoolean("locked")
        if (locked) toggleTools(view, false)
        val layout = params ?: window().also { params = it }
        fit(view, layout)
        layout.flags = flags(locked)
        // Android 12+ lets touches through another app's window only when it is translucent enough.
        layout.alpha = if (locked && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            activity.getSystemService(InputManager::class.java)?.maximumObscuringOpacityForTouch ?: 0.8f
        } else {
            1f
        }
        try {
            if (root == null) {
                windows.addView(view, layout)
                root = view
            } else {
                windows.updateViewLayout(view, layout)
            }
        } catch (error: RuntimeException) {
            Log.w(TAG, "The lyrics were refused", error)
            root = null
        }
    }

    fun hide() {
        val view = root ?: return
        root = null
        try {
            windows.removeView(view)
        } catch (error: RuntimeException) {
            Log.w(TAG, "The lyrics were gone", error)
        }
    }

    fun resetPlace() {
        places.edit().clear().apply()
        params = null
        hide()
    }

    private fun flags(locked: Boolean): Int {
        val base = WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
        return if (locked) base or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE else base
    }

    private fun window(): WindowManager.LayoutParams {
        val type = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
        } else {
            @Suppress("DEPRECATION")
            WindowManager.LayoutParams.TYPE_PHONE
        }
        return WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT,
            type, flags(false), PixelFormat.TRANSLUCENT,
        ).apply {
            gravity = Gravity.TOP or Gravity.CENTER_HORIZONTAL // x: from the middle, whatever the width
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) setCanPlayMoveAnimation(false)
        }
    }

    /** The kept place on the screen as it is now, with all of [view] on it. */
    private fun fit(view: View, layout: WindowManager.LayoutParams) {
        val widest = (screen.widthPixels * WIDEST).toInt()
        line.maxWidth = widest
        following.maxWidth = widest
        view.measure(
            View.MeasureSpec.makeMeasureSpec(screen.widthPixels, View.MeasureSpec.AT_MOST),
            View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED),
        )
        val x = (places.getFloat(PLACE_X, 0f) * screen.widthPixels).toInt()
        val y = (places.getFloat(PLACE_Y, dp(96).toFloat() / screen.heightPixels) * screen.heightPixels).toInt()
        move(layout, x, y, view.measuredWidth, view.measuredHeight)
    }

    private fun move(layout: WindowManager.LayoutParams, x: Int, y: Int, width: Int, height: Int) {
        val side = maxOf(0, (screen.widthPixels - width) / 2)
        layout.x = x.coerceIn(-side, side)
        layout.y = y.coerceIn(0, maxOf(0, screen.heightPixels - height))
    }

    /** The line, and a word when the screen turns under it. */
    private inner class Panel : LinearLayout(activity) {
        override fun onConfigurationChanged(newConfig: Configuration?) {
            super.onConfigurationChanged(newConfig)
            post { refit() }
        }
    }

    private fun refit() {
        val view = root ?: return
        val layout = params ?: return
        fit(view, layout)
        windows.updateViewLayout(view, layout)
    }

    private fun toggleTools(view: View, shown: Boolean) {
        tools.visibility = if (shown) View.VISIBLE else View.GONE
        view.background = if (!shown) null else GradientDrawable().apply {
            setColor(Color.argb(150, 0, 0, 0))
            cornerRadius = dp(14).toFloat()
        }
    }

    private fun label(lines: Int): TextView = TextView(activity).apply {
        gravity = Gravity.CENTER
        maxLines = lines
        ellipsize = TextUtils.TruncateAt.END
        typeface = Typeface.DEFAULT_BOLD
        setShadowLayer(dp(3).toFloat(), 0f, 0f, Color.BLACK) // readable on any background
    }

    private fun button(icon: Int, name: String, run: () -> Unit): ImageButton = ImageButton(activity).apply {
        setImageResource(icon)
        setColorFilter(Color.WHITE)
        setBackgroundColor(Color.TRANSPARENT)
        contentDescription = name
        layoutParams = LinearLayout.LayoutParams(dp(48), dp(44))
        setOnClickListener { run() }
    }

    private fun build(): LinearLayout {
        line = label(2)
        following = label(1).apply { alpha = 0.8f }
        play = button(android.R.drawable.ic_media_pause, "") { command("toggle") }
        tools = LinearLayout(activity).apply {
            gravity = Gravity.CENTER
            visibility = View.GONE
            addView(button(android.R.drawable.ic_media_previous,
                PlaybackBridge.text("Previous", "上一首", "前のトラック")) { command("previous") })
            addView(play)
            addView(button(android.R.drawable.ic_media_next,
                PlaybackBridge.text("Next", "下一首", "次のトラック")) { command("next") })
            addView(button(android.R.drawable.ic_lock_lock,
                PlaybackBridge.text("Lock (unlock in the app)", "锁定（在应用内解锁）", "ロック（アプリで解除）")) { command("lyrics_lock") })
            addView(button(android.R.drawable.ic_menu_close_clear_cancel,
                PlaybackBridge.text("Close", "关闭", "閉じる")) { command("lyrics_off") })
        }
        val view = Panel().apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(dp(12), dp(6), dp(12), dp(6))
            addView(line, LinearLayout.LayoutParams(-2, -2))
            addView(following, LinearLayout.LayoutParams(-2, -2))
            addView(tools, LinearLayout.LayoutParams(-2, -2))
        }
        val slop = ViewConfiguration.get(activity).scaledTouchSlop
        var fromX = 0f
        var fromY = 0f
        var startX = 0
        var startY = 0
        var dragged = false
        view.setOnTouchListener { touched, event ->
            val layout = params
            if (layout != null) {
                when (event.actionMasked) {
                    MotionEvent.ACTION_DOWN -> {
                        fromX = event.rawX
                        fromY = event.rawY
                        startX = layout.x
                        startY = layout.y
                        dragged = false
                    }
                    MotionEvent.ACTION_MOVE -> {
                        val movedX = event.rawX - fromX
                        val movedY = event.rawY - fromY
                        if (dragged || hypot(movedX, movedY) > slop) {
                            dragged = true
                            move(layout, startX + movedX.toInt(), startY + movedY.toInt(), touched.width, touched.height)
                            if (root != null) windows.updateViewLayout(touched, layout)
                            // Kept as it goes: a new line drawn meanwhile takes the place from here.
                            places.edit().putFloat(PLACE_X, layout.x.toFloat() / screen.widthPixels)
                                .putFloat(PLACE_Y, layout.y.toFloat() / screen.heightPixels).apply()
                        }
                    }
                    MotionEvent.ACTION_UP -> if (!dragged) {
                        touched.performClick()
                        toggleTools(touched, tools.visibility != View.VISIBLE)
                        refit() // the buttons are wider than a short line
                    }
                }
            }
            true
        }
        return view
    }
}
