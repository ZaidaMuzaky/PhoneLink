package dev.phonelink.companion.transfer

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.widget.Toast
import dev.phonelink.companion.net.ConnectionState
import dev.phonelink.companion.service.ConnectionForegroundService

class ShareActivity : Activity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        handleShareIntent(intent)
        finish()
    }

    private fun handleShareIntent(incoming: Intent?) {
        if (incoming == null) {
            showToast("No supported files to send")
            return
        }

        val singleStream = runCatching {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                incoming.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
            } else {
                @Suppress("DEPRECATION")
                incoming.getParcelableExtra(Intent.EXTRA_STREAM) as? Uri
            }
        }.getOrNull()?.toString()

        val multipleStreams = runCatching {
            val list = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                incoming.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java)
            } else {
                @Suppress("DEPRECATION")
                incoming.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)
            }
            list?.mapNotNull { it?.toString() }
        }.getOrNull()

        val clipDataUris: List<String>? = runCatching {
            val clip = incoming.clipData
            if (clip == null) {
                null
            } else {
                buildList<String>(clip.itemCount) {
                    for (i in 0 until clip.itemCount) {
                        clip.getItemAt(i)?.uri?.toString()?.let(::add)
                    }
                }
            }
        }.getOrNull()

        val uriStrings = ShareIntentParser.extractStreamUris(
            action = incoming.action,
            singleStream = singleStream,
            multipleStreams = multipleStreams,
            clipDataUris = clipDataUris,
        )

        if (uriStrings.isEmpty()) {
            showToast("No supported files to send")
            return
        }

        if (ConnectionForegroundService.connectionState.value !is ConnectionState.Connected) {
            showToast("Connect to desktop first to send files")
            return
        }

        val uris = uriStrings.map { Uri.parse(it) }
        val started = runCatching {
            ConnectionForegroundService.sendFiles(applicationContext, uris)
        }
        if (started.isSuccess) {
            showToast("Sending ${uris.size} file(s) to desktop…")
        } else {
            showToast("Unable to start file transfer")
        }
    }

    private fun showToast(message: String) {
        Toast.makeText(applicationContext, message, Toast.LENGTH_SHORT).show()
    }
}
