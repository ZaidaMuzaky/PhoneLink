package dev.phonelink.companion.screen

import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.media.projection.MediaProjectionConfig
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts

class ScreenCaptureActivity : ComponentActivity() {

    private var maxSize: Int = DEFAULT_MAX_SIZE
    private var fps: Int = DEFAULT_FPS
    private var bitrateBps: Int = DEFAULT_BITRATE_BPS

    private val captureLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult(),
    ) { result ->
        val data = result.data
        if (result.resultCode == RESULT_OK && data != null) {
            ScreenCaptureForegroundService.startCapture(
                context = this,
                resultCode = result.resultCode,
                resultData = data,
                maxSize = maxSize,
                fps = fps,
                bitrateBps = bitrateBps,
            )
        } else {
            ScreenSessionBridge.emitStopped("permission_denied")
        }
        finish()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        getSystemService(NotificationManager::class.java)
            ?.cancel(ScreenSessionBridge.CAPTURE_PROMPT_NOTIF_ID)

        maxSize = intent.getIntExtra(EXTRA_MAX_SIZE, DEFAULT_MAX_SIZE)
        fps = intent.getIntExtra(EXTRA_FPS, DEFAULT_FPS)
        bitrateBps = intent.getIntExtra(EXTRA_BITRATE_BPS, DEFAULT_BITRATE_BPS)

        if (savedInstanceState != null) {
            return
        }

        val projectionManager = getSystemService(MediaProjectionManager::class.java)
        if (projectionManager == null) {
            ScreenSessionBridge.emitStopped("encoder_error")
            finish()
            return
        }

        val captureIntent = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            projectionManager.createScreenCaptureIntent(
                MediaProjectionConfig.createConfigForDefaultDisplay(),
            )
        } else {
            projectionManager.createScreenCaptureIntent()
        }

        runCatching {
            captureLauncher.launch(captureIntent)
        }.onFailure {
            ScreenSessionBridge.emitStopped("permission_denied")
            finish()
        }
    }

    companion object {
        const val EXTRA_MAX_SIZE = "max_size"
        const val EXTRA_FPS = "fps"
        const val EXTRA_BITRATE_BPS = "bitrate_bps"

        const val DEFAULT_MAX_SIZE = 1080
        const val DEFAULT_FPS = 30
        const val DEFAULT_BITRATE_BPS = 4_000_000

        fun createIntent(
            context: Context,
            maxSize: Int = DEFAULT_MAX_SIZE,
            fps: Int = DEFAULT_FPS,
            bitrateBps: Int = DEFAULT_BITRATE_BPS,
        ): Intent = Intent(context, ScreenCaptureActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            putExtra(EXTRA_MAX_SIZE, maxSize)
            putExtra(EXTRA_FPS, fps)
            putExtra(EXTRA_BITRATE_BPS, bitrateBps)
        }
    }
}
