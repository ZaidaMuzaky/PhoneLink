package dev.phonelink.companion.device

import android.app.NotificationManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.media.AudioManager
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.wifi.SupplicantState
import android.net.wifi.WifiInfo
import android.net.wifi.WifiManager
import android.os.BatteryManager
import android.os.PowerManager
import android.app.KeyguardManager
import androidx.core.content.ContextCompat
import dev.phonelink.companion.protocol.DeviceStatusPayload
import dev.phonelink.companion.protocol.LockStatePayload
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

object DeviceStatusMapper {

    fun computeBatteryPct(level: Int, scale: Int): Int {
        if (level < 0 || scale <= 0) return -1
        return ((level * 100) / scale).coerceIn(0, 100)
    }

    fun isChargingStatus(status: Int): Boolean =
        status == BatteryManager.BATTERY_STATUS_CHARGING ||
            status == BatteryManager.BATTERY_STATUS_FULL

    fun rssiToSignalBars(rssi: Int): Int = when {
        rssi <= -100 || rssi == Int.MIN_VALUE -> 0
        rssi in -99..-80 -> 1
        rssi in -79..-70 -> 2
        rssi in -69..-60 -> 3
        else -> 4
    }

    fun sanitizeSsid(rawSsid: String?): String {
        val trimmed = rawSsid?.trim() ?: return ""
        if (trimmed.isEmpty()) return ""
        val unquoted = if (trimmed.length >= 2 && trimmed.startsWith("\"") && trimmed.endsWith("\"")) {
            trimmed.substring(1, trimmed.length - 1).trim()
        } else {
            trimmed
        }
        if (
            unquoted.isEmpty() ||
            unquoted.equals("<unknown ssid>", ignoreCase = true) ||
            unquoted.equals("0x", ignoreCase = true)
        ) {
            return ""
        }
        return unquoted
    }

    fun ringerModeToWire(mode: Int): String = when (mode) {
        AudioManager.RINGER_MODE_VIBRATE -> "vibrate"
        AudioManager.RINGER_MODE_SILENT -> "silent"
        else -> "normal"
    }

    fun isDndEnabled(interruptionFilter: Int): Boolean =
        interruptionFilter != NotificationManager.INTERRUPTION_FILTER_ALL &&
            interruptionFilter != NotificationManager.INTERRUPTION_FILTER_UNKNOWN
}

class DeviceStatusMonitor(private val context: Context) {

    private val appContext = context.applicationContext
    private val batteryManager = appContext.getSystemService(Context.BATTERY_SERVICE) as? BatteryManager
    private val connectivityManager =
        appContext.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager
    private val wifiManager = appContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
    private val notificationManager =
        appContext.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
    private val audioManager = appContext.getSystemService(Context.AUDIO_SERVICE) as? AudioManager
    private val keyguardManager =
        appContext.getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager
    private val powerManager = appContext.getSystemService(Context.POWER_SERVICE) as? PowerManager

    private val stateLock = Any()
    private val wifiNetworks = LinkedHashMap<Network, WifiInfo?>()
    private var started = false
    private var receiverRegistered = false
    private var networkCallbackRegistered = false

    private val _deviceStatus = MutableStateFlow(readDeviceStatus())
    val deviceStatus: StateFlow<DeviceStatusPayload> = _deviceStatus.asStateFlow()

    private val _lockState = MutableStateFlow(readLockState())
    val lockState: StateFlow<LockStatePayload> = _lockState.asStateFlow()

    private val statusReceiver = object : BroadcastReceiver() {
        override fun onReceive(ctx: Context?, intent: Intent?) {
            when (intent?.action) {
                Intent.ACTION_BATTERY_CHANGED -> {
                    _deviceStatus.value = readDeviceStatus(batteryIntent = intent)
                }

                NotificationManager.ACTION_INTERRUPTION_FILTER_CHANGED,
                AudioManager.RINGER_MODE_CHANGED_ACTION,
                -> {
                    _deviceStatus.value = readDeviceStatus()
                }

                Intent.ACTION_SCREEN_OFF -> {
                    _lockState.value = readLockState(screenOnOverride = false)
                }

                Intent.ACTION_SCREEN_ON -> {
                    _lockState.value = readLockState(screenOnOverride = true)
                }

                Intent.ACTION_USER_PRESENT -> {
                    _lockState.value = readLockState()
                }
            }
        }
    }

    private val wifiCallback =
        object : ConnectivityManager.NetworkCallback(
            ConnectivityManager.NetworkCallback.FLAG_INCLUDE_LOCATION_INFO,
        ) {
            override fun onAvailable(network: Network) {
                val info = runCatching {
                    connectivityManager?.getNetworkCapabilities(network)?.transportInfo as? WifiInfo
                }.getOrNull()
                synchronized(stateLock) {
                    wifiNetworks[network] = info
                }
                _deviceStatus.value = readDeviceStatus()
            }

            override fun onCapabilitiesChanged(
                network: Network,
                networkCapabilities: NetworkCapabilities,
            ) {
                val info = networkCapabilities.transportInfo as? WifiInfo
                synchronized(stateLock) {
                    wifiNetworks[network] = info
                }
                _deviceStatus.value = readDeviceStatus()
            }

            override fun onLost(network: Network) {
                synchronized(stateLock) {
                    wifiNetworks.remove(network)
                }
                _deviceStatus.value = readDeviceStatus()
            }
        }

    fun start() {
        synchronized(stateLock) {
            if (started) return
            started = true
        }

        val filter = IntentFilter().apply {
            addAction(Intent.ACTION_BATTERY_CHANGED)
            addAction(NotificationManager.ACTION_INTERRUPTION_FILTER_CHANGED)
            addAction(AudioManager.RINGER_MODE_CHANGED_ACTION)
            addAction(Intent.ACTION_SCREEN_OFF)
            addAction(Intent.ACTION_SCREEN_ON)
            addAction(Intent.ACTION_USER_PRESENT)
        }
        val regOk = runCatching {
            ContextCompat.registerReceiver(
                appContext,
                statusReceiver,
                filter,
                ContextCompat.RECEIVER_NOT_EXPORTED,
            )
            true
        }.getOrDefault(false)

        val wifiRequest = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .build()
        val netOk = runCatching {
            connectivityManager?.registerNetworkCallback(wifiRequest, wifiCallback)
            connectivityManager != null
        }.getOrDefault(false)

        synchronized(stateLock) {
            receiverRegistered = regOk
            networkCallbackRegistered = netOk
        }

        refreshNow()
    }

    fun stop() {
        val shouldUnregisterReceiver: Boolean
        val shouldUnregisterNetwork: Boolean
        synchronized(stateLock) {
            if (!started) return
            started = false
            shouldUnregisterReceiver = receiverRegistered
            shouldUnregisterNetwork = networkCallbackRegistered
            receiverRegistered = false
            networkCallbackRegistered = false
            wifiNetworks.clear()
        }

        if (shouldUnregisterReceiver) {
            runCatching { appContext.unregisterReceiver(statusReceiver) }
        }
        if (shouldUnregisterNetwork) {
            runCatching { connectivityManager?.unregisterNetworkCallback(wifiCallback) }
        }
    }

    fun refreshNow() {
        _deviceStatus.value = readDeviceStatus()
        _lockState.value = readLockState()
    }

    private fun readDeviceStatus(batteryIntent: Intent? = null): DeviceStatusPayload {
        val (batteryPct, charging) = readBattery(batteryIntent)
        val (wifiConnected, wifiSsid, wifiSignal) = readWifi()

        val filter = runCatching {
            notificationManager?.currentInterruptionFilter ?: NotificationManager.INTERRUPTION_FILTER_ALL
        }.getOrDefault(NotificationManager.INTERRUPTION_FILTER_ALL)
        val dndEnabled = DeviceStatusMapper.isDndEnabled(filter)
        val dndAccess = runCatching {
            notificationManager?.isNotificationPolicyAccessGranted == true
        }.getOrDefault(false)

        val rawRinger = runCatching {
            audioManager?.ringerMode ?: AudioManager.RINGER_MODE_NORMAL
        }.getOrDefault(AudioManager.RINGER_MODE_NORMAL)
        val ringerMode = DeviceStatusMapper.ringerModeToWire(rawRinger)

        return DeviceStatusPayload(
            batteryPct = batteryPct,
            charging = charging,
            wifiConnected = wifiConnected,
            wifiSsid = wifiSsid,
            wifiSignal = wifiSignal,
            dndEnabled = dndEnabled,
            ringerMode = ringerMode,
            dndAccess = dndAccess,
        )
    }

    private fun readBattery(batteryIntent: Intent?): Pair<Int, Boolean> {
        val intent = batteryIntent ?: runCatching {
            ContextCompat.registerReceiver(
                appContext,
                null,
                IntentFilter(Intent.ACTION_BATTERY_CHANGED),
                ContextCompat.RECEIVER_NOT_EXPORTED,
            )
        }.getOrNull()

        val batteryPct = if (intent != null) {
            val level = intent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
            val scale = intent.getIntExtra(BatteryManager.EXTRA_SCALE, -1)
            DeviceStatusMapper.computeBatteryPct(level, scale)
        } else {
            val capacity = runCatching {
                batteryManager?.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) ?: -1
            }.getOrDefault(-1)
            if (capacity in 0..100) capacity else -1
        }

        val charging = if (intent != null) {
            val status = intent.getIntExtra(BatteryManager.EXTRA_STATUS, -1)
            DeviceStatusMapper.isChargingStatus(status)
        } else {
            runCatching { batteryManager?.isCharging == true }.getOrDefault(false)
        }

        return batteryPct to charging
    }

    private fun readWifi(): Triple<Boolean, String, Int> {
        val trackedEntry = synchronized(stateLock) {
            wifiNetworks.entries.lastOrNull()
        }

        if (trackedEntry != null) {
            val info = trackedEntry.value ?: legacyWifiInfoFallback()
            val ssid = DeviceStatusMapper.sanitizeSsid(info?.ssid)
            val signal = info?.let { DeviceStatusMapper.rssiToSignalBars(it.rssi) } ?: 0
            return Triple(true, ssid, signal)
        }

        val activeCaps = runCatching {
            val active = connectivityManager?.activeNetwork ?: return@runCatching null
            connectivityManager?.getNetworkCapabilities(active)
        }.getOrNull()

        if (activeCaps?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true) {
            val info = (activeCaps.transportInfo as? WifiInfo) ?: legacyWifiInfoFallback()
            val ssid = DeviceStatusMapper.sanitizeSsid(info?.ssid)
            val signal = info?.let { DeviceStatusMapper.rssiToSignalBars(it.rssi) } ?: 0
            return Triple(true, ssid, signal)
        }

        val fallbackInfo = legacyWifiInfoFallback()
        if (
            fallbackInfo != null &&
            fallbackInfo.networkId != -1 &&
            fallbackInfo.supplicantState == SupplicantState.COMPLETED
        ) {
            val ssid = DeviceStatusMapper.sanitizeSsid(fallbackInfo.ssid)
            val signal = DeviceStatusMapper.rssiToSignalBars(fallbackInfo.rssi)
            return Triple(true, ssid, signal)
        }

        return Triple(false, "", 0)
    }

    @Suppress("DEPRECATION")
    private fun legacyWifiInfoFallback(): WifiInfo? =
        runCatching { wifiManager?.connectionInfo }.getOrNull()

    private fun readLockState(screenOnOverride: Boolean? = null): LockStatePayload {
        val locked = runCatching {
            keyguardManager?.isKeyguardLocked == true
        }.getOrDefault(false)
        val screenOn = screenOnOverride ?: runCatching {
            powerManager?.isInteractive == true
        }.getOrDefault(false)
        return LockStatePayload(locked = locked, screenOn = screenOn)
    }
}
