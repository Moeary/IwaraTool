package __PACKAGE__

import android.content.res.Configuration
import io.flutter.embedding.android.FlutterFragmentActivity
import io.flutter.embedding.engine.FlutterEngine

// Flet's MainActivity plus the player's picture-in-picture and background
// playback (PlaybackBridge.kt); scripts/tools/flet_build.py puts it in place.
class MainActivity : FlutterFragmentActivity() {
    private val playback = PlaybackBridge(this)

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        playback.attach(flutterEngine.dartExecutor.binaryMessenger)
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
        playback.detach()
        super.onDestroy()
    }
}
