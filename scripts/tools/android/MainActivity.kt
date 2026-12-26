package __PACKAGE__

import android.app.Activity
import android.content.Intent
import android.content.res.Configuration
import android.os.Build
import android.view.WindowManager
import androidx.activity.result.contract.ActivityResultContracts
import io.flutter.embedding.android.FlutterFragmentActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

// Flet's MainActivity plus the player's picture-in-picture and background
// playback (PlaybackBridge.kt) and a work's files (WorkFiles.kt); scripts/tools/flet_build.py puts it in place.
class MainActivity : FlutterFragmentActivity() {
    private val playback = PlaybackBridge(this)
    private val files = WorkFiles(this)
    private var loginChannel: MethodChannel? = null
    private var windowChannel: MethodChannel? = null
    private var pendingLogin: MethodChannel.Result? = null
    private val signIn = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val pending = pendingLogin
        pendingLogin = null
        when (result.resultCode) {
            Activity.RESULT_OK -> pending?.success(result.data?.getStringExtra("session").orEmpty())
            Activity.RESULT_CANCELED -> pending?.success("")
            else -> pending?.error("unavailable", "Sign-in window unavailable", null)
        }
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        playback.attach(flutterEngine.dartExecutor.binaryMessenger)
        files.attach(flutterEngine.dartExecutor.binaryMessenger)
        loginChannel = MethodChannel(flutterEngine.dartExecutor.binaryMessenger,
            "io.github.moeary.iwaratool/site_sign_in").apply {
            setMethodCallHandler { call, result ->
                when {
                    call.method != "open" -> result.notImplemented()
                    pendingLogin != null || Build.VERSION.SDK_INT < 28 ->
                        result.error("unavailable", "No isolated sign-in window", null)
                    else -> {
                        pendingLogin = result
                        try {
                            signIn.launch(Intent(this@MainActivity, SiteSignInActivity::class.java)
                                .putExtra("language", call.argument<String>("lang"))
                                .putExtra("site", call.argument<String>("site")))
                        } catch (_: RuntimeException) {
                            pendingLogin = null
                            result.error("unavailable", "Sign-in window unavailable", null)
                        }
                    }
                }
            }
        }
        // Privacy mode (Settings → History and privacy): no picture of the app in recent apps.
        windowChannel = MethodChannel(flutterEngine.dartExecutor.binaryMessenger,
            "io.github.moeary.iwaratool/window").apply {
            setMethodCallHandler { call, result ->
                if (call.method != "setPrivate") {
                    result.notImplemented()
                } else {
                    setPrivate(call.arguments as? Boolean ?: false)
                    result.success(true)
                }
            }
        }
    }

    private fun setPrivate(on: Boolean) {
        if (Build.VERSION.SDK_INT >= 33) {
            setRecentsScreenshotEnabled(!on)  // screenshots still work
        } else if (on) {
            window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)  // older: the only way, blocks screenshots too
        } else {
            window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
        }
    }

    override fun onStart() {
        super.onStart()
        playback.stopped = false
    }

    override fun onStop() {
        playback.stopped = true
        super.onStop()
    }

    override fun onUserLeaveHint() {
        super.onUserLeaveHint()
        playback.onUserLeaveHint()
    }

    override fun onPictureInPictureModeChanged(isInPictureInPictureMode: Boolean, newConfig: Configuration) {
        super.onPictureInPictureModeChanged(isInPictureInPictureMode, newConfig)
        playback.onPictureInPictureModeChanged(isInPictureInPictureMode)
    }

    override fun onDestroy() {
        loginChannel?.setMethodCallHandler(null)
        windowChannel?.setMethodCallHandler(null)
        pendingLogin?.success("")
        pendingLogin = null
        files.detach()
        playback.detach()
        super.onDestroy()
    }
}
