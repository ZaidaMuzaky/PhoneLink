package dev.phonelink.companion.net

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager
import android.os.Build
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.net.Inet4Address
import java.util.Locale
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executor
import java.util.concurrent.Executors
import kotlin.coroutines.resume

internal fun safeExecutor(delegate: Executor): Executor = Executor { command ->
    runCatching { delegate.execute(command) }
}

data class DiscoveredHost(
    val host: String,
    val port: Int,
    val hostName: String,
    val fpPrefix: String,
)

class DiscoveryClient(context: Context) {

    private val appContext = context.applicationContext
    private val nsdManager = appContext.getSystemService(Context.NSD_SERVICE) as NsdManager
    private val wifiManager = appContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
    private val connectivityManager =
        appContext.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
    private val nsdCallbackExecutor: Executor = safeExecutor(
        Executors.newSingleThreadExecutor { runnable ->
            Thread(runnable, "phonelink-nsd-cb").apply { isDaemon = true }
        },
    )

    fun discover(
        expectedFpPrefix: String,
        timeoutMs: Long = DEFAULT_BROWSE_TIMEOUT_MS,
    ): Flow<DiscoveredHost> = callbackFlow {
        val normalizedExpected = expectedFpPrefix.trim().take(16).lowercase(Locale.ROOT)
        val multicastLock = wifiManager.createMulticastLock("phonelink_nsd").apply {
            setReferenceCounted(false)
            runCatching { acquire() }
        }
        val cleanups = CopyOnWriteArrayList<() -> Unit>()
        val resolveMutex = Mutex()

        val discoveryListener = object : NsdManager.DiscoveryListener {
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {
                close()
            }

            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {
                // No-op during shutdown.
            }

            override fun onDiscoveryStarted(serviceType: String) {
                // Discovery active.
            }

            override fun onDiscoveryStopped(serviceType: String) {
                // Discovery stopped.
            }

            override fun onServiceFound(serviceInfo: NsdServiceInfo) {
                val foundType = serviceInfo.serviceType ?: return
                if (!foundType.contains(SERVICE_TYPE_BASE, ignoreCase = true)) {
                    return
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                    val infoCallback = object : NsdManager.ServiceInfoCallback {
                        override fun onServiceInfoCallbackRegistrationFailed(errorCode: Int) = Unit

                        override fun onServiceUpdated(updatedInfo: NsdServiceInfo) {
                            extractDiscoveredHost(updatedInfo, normalizedExpected)?.let { host ->
                                trySend(host)
                            }
                        }

                        override fun onServiceLost() = Unit

                        override fun onServiceInfoCallbackUnregistered() = Unit
                    }
                    runCatching {
                        nsdManager.registerServiceInfoCallback(
                            serviceInfo,
                            nsdCallbackExecutor,
                            infoCallback,
                        )
                        cleanups.add {
                            runCatching { nsdManager.unregisterServiceInfoCallback(infoCallback) }
                        }
                    }
                } else {
                    launch {
                        val resolved = resolveMutex.withLock {
                            resolveServiceLegacy(serviceInfo)
                        }
                        if (resolved != null) {
                            extractDiscoveredHost(resolved, normalizedExpected)?.let { host ->
                                trySend(host)
                            }
                        }
                    }
                }
            }

            override fun onServiceLost(serviceInfo: NsdServiceInfo) = Unit
        }

        val started = runCatching {
            nsdManager.discoverServices(SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, discoveryListener)
            true
        }.getOrDefault(false)

        if (!started) {
            runCatching { if (multicastLock.isHeld) multicastLock.release() }
            close()
            return@callbackFlow
        }

        val timeoutJob = launch {
            delay(timeoutMs)
            close()
        }

        awaitClose {
            timeoutJob.cancel()
            cleanups.forEach { cleanup -> runCatching { cleanup() } }
            cleanups.clear()
            runCatching { nsdManager.stopServiceDiscovery(discoveryListener) }
            runCatching { if (multicastLock.isHeld) multicastLock.release() }
        }
    }

    fun observeWifiOrVpnNetwork(): Flow<Network?> = callbackFlow {
        val lock = Any()
        val wifiNetworks = LinkedHashSet<Network>()
        val vpnNetworks = LinkedHashSet<Network>()

        fun preferredNetworkLocked(): Network? =
            vpnNetworks.lastOrNull() ?: wifiNetworks.lastOrNull()

        fun seedActiveNetwork() {
            val active = connectivityManager.activeNetwork
            val caps = active?.let { connectivityManager.getNetworkCapabilities(it) }
            synchronized(lock) {
                if (active != null && caps != null) {
                    if (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) {
                        vpnNetworks.add(active)
                    } else if (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                        wifiNetworks.add(active)
                    }
                }
                trySend(preferredNetworkLocked())
            }
        }

        val wifiCallback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                synchronized(lock) {
                    wifiNetworks.add(network)
                    trySend(preferredNetworkLocked())
                }
            }

            override fun onLost(network: Network) {
                synchronized(lock) {
                    wifiNetworks.remove(network)
                    trySend(preferredNetworkLocked())
                }
            }
        }

        val vpnCallback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                synchronized(lock) {
                    vpnNetworks.add(network)
                    trySend(preferredNetworkLocked())
                }
            }

            override fun onLost(network: Network) {
                synchronized(lock) {
                    vpnNetworks.remove(network)
                    trySend(preferredNetworkLocked())
                }
            }
        }

        seedActiveNetwork()

        val wifiRequest = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .build()
        val vpnRequest = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_VPN)
            .removeCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)
            .build()

        runCatching { connectivityManager.registerNetworkCallback(wifiRequest, wifiCallback) }
        runCatching { connectivityManager.registerNetworkCallback(vpnRequest, vpnCallback) }

        awaitClose {
            runCatching { connectivityManager.unregisterNetworkCallback(wifiCallback) }
            runCatching { connectivityManager.unregisterNetworkCallback(vpnCallback) }
        }
    }.distinctUntilChanged()

    @Suppress("DEPRECATION")
    private suspend fun resolveServiceLegacy(serviceInfo: NsdServiceInfo): NsdServiceInfo? =
        suspendCancellableCoroutine { cont ->
            val listener = object : NsdManager.ResolveListener {
                override fun onResolveFailed(info: NsdServiceInfo, errorCode: Int) {
                    if (cont.isActive) cont.resume(null)
                }

                override fun onServiceResolved(info: NsdServiceInfo) {
                    if (cont.isActive) cont.resume(info)
                }
            }
            try {
                nsdManager.resolveService(serviceInfo, listener)
            } catch (_: Exception) {
                if (cont.isActive) cont.resume(null)
            }
        }

    private fun extractDiscoveredHost(
        serviceInfo: NsdServiceInfo,
        expectedPrefix: String,
    ): DiscoveredHost? {
        val attrs = serviceInfo.attributes
        val version = attrs["v"]?.toString(Charsets.UTF_8)
        if (version != "1") return null

        val fp = attrs["fp"]?.toString(Charsets.UTF_8)?.lowercase(Locale.ROOT) ?: return null
        if (expectedPrefix.isNotEmpty() && !fp.equals(expectedPrefix, ignoreCase = true)) {
            return null
        }

        val port = serviceInfo.port
        if (port !in 1..65535) return null

        val address = selectPreferredAddress(serviceInfo) ?: return null
        val hostAddress = address.hostAddress ?: return null
        val hostName = attrs["host"]?.toString(Charsets.UTF_8)?.takeIf { it.isNotBlank() }
            ?: serviceInfo.serviceName?.takeIf { it.isNotBlank() }
            ?: hostAddress

        return DiscoveredHost(
            host = hostAddress,
            port = port,
            hostName = hostName,
            fpPrefix = fp,
        )
    }

    private fun selectPreferredAddress(serviceInfo: NsdServiceInfo): Inet4Address? {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            val addresses = serviceInfo.hostAddresses
            if (addresses.isEmpty()) return null
            val ipv4Addresses = addresses.filterIsInstance<Inet4Address>()
            return ipv4Addresses.firstOrNull { !it.isLoopbackAddress && !it.isLinkLocalAddress }
                ?: ipv4Addresses.firstOrNull()
        }
        @Suppress("DEPRECATION")
        return serviceInfo.host as? Inet4Address
    }

    companion object {
        const val SERVICE_TYPE_BASE = "_phonelink._tcp"
        const val SERVICE_TYPE = "_phonelink._tcp."
        const val DEFAULT_BROWSE_TIMEOUT_MS = 15_000L
    }
}
