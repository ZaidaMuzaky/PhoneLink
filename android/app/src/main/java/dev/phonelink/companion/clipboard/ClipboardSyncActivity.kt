package dev.phonelink.companion.clipboard

import android.app.Activity
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.widget.Toast
import dev.phonelink.companion.net.ConnectionState
import dev.phonelink.companion.protocol.Phase2Plan2Limits
import dev.phonelink.companion.service.ConnectionForegroundService
import java.util.concurrent.atomic.AtomicBoolean

class ClipboardSyncActivity : Activity() {

    private val handled = AtomicBoolean(false)
    private val mainHandler = Handler(Looper.getMainLooper())
    private val timeoutRunnable = Runnable { finish() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        mainHandler.postDelayed(timeoutRunnable, FOCUS_TIMEOUT_MS)
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (!hasFocus) return
        if (!handled.compareAndSet(false, true)) return
        mainHandler.removeCallbacks(timeoutRunnable)
        readAndDispatchClipboard()
        finish()
    }

    override fun onDestroy() {
        mainHandler.removeCallbacks(timeoutRunnable)
        super.onDestroy()
    }

    private fun readAndDispatchClipboard() {
        if (ConnectionForegroundService.connectionState.value !is ConnectionState.Connected) {
            showToast("Connect to desktop first")
            return
        }

        val cm = getSystemService(ClipboardManager::class.java)
        if (cm == null) {
            showToast("Clipboard is empty")
            return
        }

        val clip = try {
            cm.primaryClip
        } catch (_: SecurityException) {
            null
        }
        if (clip == null || clip.itemCount <= 0) {
            showToast("Clipboard is empty")
            return
        }

        if (ClipboardBridge.isClipSensitive(clip.description)) {
            return
        }

        val item = clip.getItemAt(0)
        val text = item.text?.toString()
        if (!text.isNullOrEmpty()) {
            val utf8Size = text.toByteArray(Charsets.UTF_8).size
            if (utf8Size > Phase2Plan2Limits.MAX_CLIPBOARD_TEXT_BYTES) {
                showToast("Clipboard item exceeds size limit")
                return
            }
            val started = runCatching {
                ConnectionForegroundService.sendClipboardText(applicationContext, text, force = true)
            }
            if (started.isSuccess) {
                showToast("Sending clipboard text…")
            } else {
                showToast("Unable to send clipboard text")
            }
            return
        }

        val uri = item.uri
        val isImageMime = uri != null && (
            clip.description?.hasMimeType("image/*") == true ||
                runCatching {
                    contentResolver.getType(uri)?.startsWith("image/") == true
                }.getOrDefault(false)
            )
        if (uri != null && isImageMime) {
            val started = runCatching {
                ConnectionForegroundService.sendClipboardImage(applicationContext, uri, force = true)
            }
            if (started.isSuccess) {
                showToast("Sending clipboard image…")
            } else {
                showToast("Unable to send clipboard image")
            }
            return
        }

        showToast("Clipboard is empty")
    }

    private fun showToast(message: String) {
        Toast.makeText(applicationContext, message, Toast.LENGTH_SHORT).show()
    }

    companion object {
        private const val FOCUS_TIMEOUT_MS = 2_500L

        fun createIntent(context: Context): Intent =
            Intent(context, ClipboardSyncActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
    }
}
