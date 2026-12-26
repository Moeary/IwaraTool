package __PACKAGE__

import android.app.Service
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.pdf.PdfRenderer
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.os.Message
import android.os.Messenger
import android.os.ParcelFileDescriptor
import android.os.Process
import android.util.Log
import kotlin.math.sqrt

/**
 * Draws a PDF's pages with Android's own renderer, in an isolated process (flet_build.py puts it in the
 * manifest): the files come from strangers, and one that breaks the renderer takes nothing else with it.
 *
 * The process can open no file and no connection. It is handed the open document ([OPEN]) and, with every
 * request, a pipe for the answer: the number of pages as text ([LOCKED] when it asks for a password), or
 * the page as a JPEG. An answer without content means it could not be done.
 */
class PdfService : Service() {
    companion object {
        const val OPEN = 1
        const val PAGE = 2
        const val FILE = "file"
        const val ANSWER = "answer"
        const val LOCKED = -1
        private const val TAG = "IwaraPdf"
        private const val PIXELS = 5_000_000.0  // a page stays sharp when it is enlarged
        private const val LONGEST = 8192.0
    }

    private val thread = HandlerThread("pdf")
    private var document: PdfRenderer? = null
    private lateinit var messenger: Messenger

    override fun onCreate() {
        super.onCreate()
        thread.start()
        messenger = Messenger(Handler(thread.looper) { message -> answer(message); true })
    }

    override fun onBind(intent: Intent?): IBinder = messenger.binder

    override fun onDestroy() {
        super.onDestroy()
        Process.killProcess(Process.myPid())  // also ends a page that would never be done
    }

    @Suppress("DEPRECATION")
    private fun answer(message: Message) {
        val data = message.data
        val pipe = data.getParcelable<ParcelFileDescriptor>(ANSWER) ?: return
        try {
            ParcelFileDescriptor.AutoCloseOutputStream(pipe).use { out ->
                when (message.what) {
                    OPEN -> out.write(open(data.getParcelable(FILE)).toString().toByteArray())
                    PAGE -> page(message.arg1)?.compress(Bitmap.CompressFormat.JPEG, 88, out)
                }
            }
        } catch (error: Exception) {
            Log.w(TAG, "The PDF could not be shown", error)
        } catch (error: OutOfMemoryError) {
            Log.w(TAG, "The page is too large", error)
        }
    }

    private fun open(file: ParcelFileDescriptor?): Int {
        document?.close()
        document = null
        if (file == null) return 0
        return try {
            PdfRenderer(file).also { document = it }.pageCount
        } catch (error: SecurityException) {
            LOCKED
        }
    }

    private fun page(index: Int): Bitmap? {
        val opened = document ?: return null
        if (index !in 0 until opened.pageCount) return null
        return opened.openPage(index).use { page ->
            val width = page.width.coerceAtLeast(1).toDouble()
            val height = page.height.coerceAtLeast(1).toDouble()
            val scale = minOf(sqrt(PIXELS / (width * height)), LONGEST / maxOf(width, height))
            Bitmap.createBitmap(
                (width * scale).toInt().coerceAtLeast(1),
                (height * scale).toInt().coerceAtLeast(1),
                Bitmap.Config.ARGB_8888,
            ).also {
                it.eraseColor(Color.WHITE)  // a page has no background of its own
                page.render(it, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
            }
        }
    }
}
