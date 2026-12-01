package dev.phonelink.companion.service

import android.app.ForegroundServiceStartNotAllowedException
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import dev.phonelink.companion.security.IdentityStore

class BootReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent?) {
        if (intent?.action != Intent.ACTION_BOOT_COMPLETED) return

        val identityStore = IdentityStore(context)
        if (!identityStore.isPaired()) return

        try {
            ConnectionForegroundService.start(context)
        } catch (e: ForegroundServiceStartNotAllowedException) {
            Log.w(TAG, "Foreground service start not allowed on boot", e)
        } catch (e: Exception) {
            Log.w(TAG, "Failed to start ConnectionForegroundService on boot", e)
        }
    }

    companion object {
        private const val TAG = "PhoneLinkBootReceiver"
    }
}
