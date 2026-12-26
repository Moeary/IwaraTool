package __PACKAGE__

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.os.Bundle
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.Message
import android.os.Messenger
import android.os.ParcelFileDescriptor
import android.util.Log
import androidx.core.content.FileProvider
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.util.UUID
import java.util.concurrent.CompletableFuture
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/** Lends other apps the one file that is opened with them (its folder: res/xml/opened_files.xml). */
class OpenedFiles : FileProvider()

/**
 * A work's files that the app's own viewers cannot read (app/ui/platform/android_files.py): a PDF page by
 * page as pictures, drawn by [PdfService], and any file in another app.
 *
 * One PDF is open at a time, named by the number its viewer gave it: a viewer that closes late does not
 * close the next one's.
 */
class WorkFiles(private val activity: Activity) {
    private companion object {
        const val TAG = "IwaraPdf"
        const val FOLDER = "opened"  // in the cache folder; holds the files handed to other apps
        const val KEPT_MS = 60 * 60 * 1000L
    }

    private class Link : ServiceConnection {
        val service = CompletableFuture<Messenger>()

        override fun onServiceConnected(name: ComponentName, binder: IBinder) {
            service.complete(Messenger(binder))
        }

        override fun onServiceDisconnected(name: ComponentName) = Unit  // its pipes end: the page stays empty
    }

    private val worker by lazy { Executors.newSingleThreadExecutor() }
    private val main by lazy { Handler(Looper.getMainLooper()) }
    private var channel: MethodChannel? = null
    @Volatile private var link: Link? = null
    @Volatile private var viewer = 0

    fun attach(messenger: BinaryMessenger) {
        channel = MethodChannel(messenger, "io.github.moeary.iwaratool/files").apply {
            setMethodCallHandler { call, result ->
                if (call.method == "close_pdf") {
                    // Not in the queue: it also ends a page that is taking too long.
                    if (number(call, "viewer") == viewer) close()
                    result.success(null)
                    return@setMethodCallHandler
                }
                val work: (() -> Any?)? = when (call.method) {
                    "open_pdf" -> ({ open(number(call, "viewer"), text(call, "path")) })
                    "pdf_page" -> ({ page(number(call, "viewer"), number(call, "index")) })
                    "open_with" -> ({ openWith(text(call, "path"), text(call, "name"), text(call, "type")) })
                    else -> null
                }
                if (work == null) result.notImplemented() else run(work, result)
            }
        }
    }

    fun detach() {
        channel?.setMethodCallHandler(null)
        channel = null
        close()
    }

    private fun number(call: MethodCall, name: String) = call.argument<Number>(name)?.toInt() ?: 0

    private fun text(call: MethodCall, name: String) = call.argument<String>(name).orEmpty()

    /** One after the other off the main thread; the answer goes back on it. */
    private fun run(work: () -> Any?, result: MethodChannel.Result) = worker.execute {
        val answer = try {
            Result.success(work())
        } catch (error: Exception) {
            Log.w(TAG, "The file could not be opened", error)
            Result.failure(error)
        }
        main.post { answer.fold({ result.success(it) }, { result.error("failed", it.javaClass.simpleName, null) }) }
    }

    private fun open(number: Int, path: String): Int {
        close()
        val opened = Link()
        val bound = activity.bindService(Intent(activity, PdfService::class.java), opened, Context.BIND_AUTO_CREATE)
        synchronized(this) {
            link = opened
            viewer = number
        }
        if (!bound) {
            close()
            return 0
        }
        val pages = ParcelFileDescriptor.open(File(path), ParcelFileDescriptor.MODE_READ_ONLY).use { file ->
            String(ask(PdfService.OPEN, file = file)).toIntOrNull() ?: 0
        }
        if (pages <= 0) close()
        return pages
    }

    private fun page(number: Int, index: Int): ByteArray =
        if (number == viewer && link != null) ask(PdfService.PAGE, index) else ByteArray(0)

    /** The renderer's answer, read until it closes the pipe: by itself, or because its process ended. */
    private fun ask(what: Int, index: Int = 0, file: ParcelFileDescriptor? = null): ByteArray {
        val service = link?.service?.get(10, TimeUnit.SECONDS) ?: return ByteArray(0)
        val (reading, writing) = ParcelFileDescriptor.createPipe()
        return ParcelFileDescriptor.AutoCloseInputStream(reading).use { answer ->
            writing.use {
                service.send(Message.obtain(null, what, index, 0).apply {
                    data = Bundle().apply {
                        putParcelable(PdfService.ANSWER, it)
                        file?.let { document -> putParcelable(PdfService.FILE, document) }
                    }
                })
            }
            answer.readBytes()
        }
    }

    @Synchronized
    private fun close() {
        link?.let(activity::unbindService)
        link = null
        viewer = 0
    }

    /** False when no app on the device opens files of this type. */
    private fun openWith(path: String, name: String, type: String): Boolean {
        val handed = File(activity.cacheDir, FOLDER)
        val old = System.currentTimeMillis() - KEPT_MS
        handed.listFiles()?.filter { it.lastModified() < old }?.forEach { it.deleteRecursively() }
        // A folder, and so an address, of its own: an app handed another file of this name may still read its address.
        val folder = File(handed, UUID.randomUUID().toString()).apply { mkdirs() }
        val plain = name.replace(Regex("[\\\\/:*?\"<>|\\p{Cntrl}]"), "_").trimStart('.').takeLast(80).ifEmpty { "file" }
        return try {
            val copy = File(path).copyTo(File(folder, plain))
            val address = FileProvider.getUriForFile(activity, "${activity.packageName}.opened", copy)
            activity.startActivity(
                Intent(Intent.ACTION_VIEW).setDataAndType(address, type).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION),
            )
            true
        } catch (error: Exception) {
            folder.deleteRecursively()
            if (error is ActivityNotFoundException) false else throw error
        }
    }
}
