package __PACKAGE__

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.Log

/** A cover from the app's image cache as the media controls take it: small, for it goes along with every update. */
object Artwork {
    private const val EDGE = 512

    fun load(path: String): Bitmap? = try {
        val size = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(path, size)
        val longest = maxOf(size.outWidth, size.outHeight)
        if (minOf(size.outWidth, size.outHeight) <= 0) {
            null
        } else {
            var sample = 1
            while (longest / (sample * 2) >= EDGE) sample *= 2
            BitmapFactory.decodeFile(path, BitmapFactory.Options().apply { inSampleSize = sample })?.let(::fit)
        }
    } catch (error: RuntimeException) {
        Log.w("IwaraPlayback", "The cover could not be read", error)
        null
    } catch (error: OutOfMemoryError) {
        Log.w("IwaraPlayback", "The cover is too large", error)
        null
    }

    private fun fit(read: Bitmap): Bitmap {
        val scale = EDGE.toFloat() / maxOf(read.width, read.height)
        if (scale >= 1f) return read
        val width = (read.width * scale).toInt().coerceAtLeast(1)
        return Bitmap.createScaledBitmap(read, width, (read.height * scale).toInt().coerceAtLeast(1), true)
    }
}
