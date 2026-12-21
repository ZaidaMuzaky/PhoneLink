package dev.phonelink.companion.net

import android.net.Network
import android.os.Build
import dev.phonelink.companion.protocol.Envelope
import dev.phonelink.companion.protocol.FrameCodec
import dev.phonelink.companion.protocol.MessageTypes
import dev.phonelink.companion.protocol.ProtocolException
import dev.phonelink.companion.protocol.makeHello
import dev.phonelink.companion.protocol.makePairRequest
import dev.phonelink.companion.protocol.makePong
import dev.phonelink.companion.security.IdentityStore
import dev.phonelink.companion.security.PairingPayload
import dev.phonelink.companion.security.certSha256Hex
import dev.phonelink.companion.security.deriveVerificationCode
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.DisposableHandle
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.isActive
import kotlinx.coroutines.job
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import java.io.IOException
import java.io.OutputStream
import java.net.Inet4Address
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Socket
import java.security.Principal
import java.security.PrivateKey
import java.security.SecureRandom
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.Locale
import java.util.UUID
import java.util.concurrent.atomic.AtomicReference
import javax.net.ssl.KeyManager
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLEngine
import javax.net.ssl.SSLSocket
import javax.net.ssl.TrustManager
import javax.net.ssl.X509ExtendedKeyManager
import javax.net.ssl.X509TrustManager

sealed interface ConnectionState {
    data object Disconnected : ConnectionState
    data object Connecting : ConnectionState
    data class Connected(val hostName: String) : ConnectionState
    data class Error(val message: String) : ConnectionState
}

class ControlClient(
    private val identityStore: IdentityStore,
    private val deviceNameProvider: () -> String = { defaultDeviceName() },
    private val onMessage: suspend (Envelope) -> Unit = {},
    private val connectTimeoutMs: Int = DEFAULT_CONNECT_TIMEOUT_MS,
    private val handshakeTimeoutMs: Int = DEFAULT_HANDSHAKE_TIMEOUT_MS,
    private val idleTimeoutMs: Int = DEFAULT_IDLE_TIMEOUT_MS,
) {
    private val writeMutex = Mutex()
    private var activeOutput: OutputStream? = null

    suspend fun pairWithQr(
        payload: PairingPayload,
        network: Network? = null,
    ): Result<Unit> = withContext(Dispatchers.IO) {
        val clientIdentity = runCatching { identityStore.getOrCreateClientIdentity() }
            .getOrElse { return@withContext Result.failure(it) }
        val sslContext = buildSslContext(
            keyManagers = null,
            trustManager = PinnedServerTrustManager(payload.certSha256),
        )

        var lastError: Throwable? = null
        for (ip in payload.ips) {
            var socket: SSLSocket? = null
            try {
                socket = openTlsSocket(
                    sslContext = sslContext,
                    host = ip,
                    port = payload.port,
                    network = network,
                    connectTimeout = connectTimeoutMs,
                    readTimeout = handshakeTimeoutMs,
                )

                val request = makePairRequest(
                    mode = "qr",
                    credential = payload.token,
                    deviceId = clientIdentity.sha256Hex,
                    deviceName = deviceNameProvider(),
                    clientCertPem = clientIdentity.certPem,
                )
                val out = socket.outputStream
                out.write(FrameCodec.encode(request))
                out.flush()

                val response = FrameCodec.read(socket.inputStream)
                if (response.type != MessageTypes.PAIR_RESULT) {
                    return@withContext Result.failure(
                        ProtocolException("Expected pair_result, got '${response.type}'"),
                    )
                }

                val accepted = response.payload["accepted"]?.jsonPrimitive?.booleanOrNull == true
                val reason = response.payload["reason"]?.jsonPrimitive?.contentOrNull ?: "rejected"
                val hostName = response.payload["host_name"]?.jsonPrimitive?.contentOrNull
                    ?.takeIf { it.isNotBlank() }
                    ?: payload.host

                if (!accepted) {
                    return@withContext Result.failure(
                        IllegalStateException("Pairing rejected: $reason"),
                    )
                }

                identityStore.pinDesktop(
                    host = ip,
                    port = payload.port,
                    hostName = hostName,
                    sha256Hex = payload.certSha256,
                )
                return@withContext Result.success(Unit)
            } catch (e: CancellationException) {
                throw e
            } catch (e: IOException) {
                lastError = e
            } catch (e: Exception) {
                return@withContext Result.failure(e)
            } finally {
                // Close pairing socket immediately after pair_result or failure.
                runCatching { socket?.close() }
            }
        }

        Result.failure(lastError ?: IOException("Unable to reach desktop on any candidate IP"))
    }

    suspend fun pairManually(
        ip: String,
        port: Int,
        code: String,
        onVerificationCode: suspend (String) -> Boolean,
        network: Network? = null,
    ): Result<Unit> = withContext(Dispatchers.IO) {
        val clientIdentity = runCatching { identityStore.getOrCreateClientIdentity() }
            .getOrElse { return@withContext Result.failure(it) }
        val capturedServerFp = AtomicReference<String?>(null)
        val sslContext = buildSslContext(
            keyManagers = null,
            trustManager = TofuCapturingTrustManager(capturedServerFp),
        )

        var socket: SSLSocket? = null
        try {
            socket = openTlsSocket(
                sslContext = sslContext,
                host = ip,
                port = port,
                network = network,
                connectTimeout = connectTimeoutMs,
                readTimeout = handshakeTimeoutMs,
            )

            val serverFp = capturedServerFp.get()
                ?: return@withContext Result.failure(
                    CertificateException("Server certificate fingerprint was not captured"),
                )

            val expectedSas = deriveVerificationCode(serverFp, clientIdentity.sha256Hex)

            val request = makePairRequest(
                mode = "manual",
                credential = code,
                deviceId = clientIdentity.sha256Hex,
                deviceName = deviceNameProvider(),
                clientCertPem = clientIdentity.certPem,
            )
            val out = socket.outputStream
            out.write(FrameCodec.encode(request))
            out.flush()

            val firstResponse = FrameCodec.read(socket.inputStream)
            if (firstResponse.type == MessageTypes.PAIR_RESULT) {
                val reason = firstResponse.payload["reason"]?.jsonPrimitive?.contentOrNull ?: "rejected"
                return@withContext Result.failure(IllegalStateException("Manual pairing rejected: $reason"))
            }
            if (firstResponse.type != MessageTypes.PAIR_CONFIRM) {
                return@withContext Result.failure(
                    ProtocolException("Expected pair_confirm, got '${firstResponse.type}'"),
                )
            }

            val serverSas = firstResponse.payload["verification_code"]?.jsonPrimitive?.contentOrNull
            if (serverSas != expectedSas) {
                return@withContext Result.failure(
                    SecurityException("SAS verification code mismatch"),
                )
            }
            val fallbackHostName = firstResponse.payload["device_name"]?.jsonPrimitive?.contentOrNull
                ?.takeIf { it.isNotBlank() }
                ?: ip

            val userApproved = onVerificationCode(expectedSas)
            if (!userApproved) {
                return@withContext Result.failure(
                    IllegalStateException("Verification code declined on device"),
                )
            }

            socket.soTimeout = MANUAL_CONFIRM_TIMEOUT_MS
            val finalResult = FrameCodec.read(socket.inputStream)
            if (finalResult.type != MessageTypes.PAIR_RESULT) {
                return@withContext Result.failure(
                    ProtocolException("Expected pair_result, got '${finalResult.type}'"),
                )
            }

            val accepted = finalResult.payload["accepted"]?.jsonPrimitive?.booleanOrNull == true
            val reason = finalResult.payload["reason"]?.jsonPrimitive?.contentOrNull ?: "rejected"
            val hostName = finalResult.payload["host_name"]?.jsonPrimitive?.contentOrNull
                ?.takeIf { it.isNotBlank() }
                ?: fallbackHostName

            if (!accepted) {
                return@withContext Result.failure(
                    IllegalStateException("Pairing rejected by desktop: $reason"),
                )
            }

            identityStore.pinDesktop(
                host = ip,
                port = port,
                hostName = hostName,
                sha256Hex = serverFp,
            )
            Result.success(Unit)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Result.failure(e)
        } finally {
            // Close pairing socket immediately after pair_result or failure.
            runCatching { socket?.close() }
        }
    }

    fun connect(
        host: String,
        port: Int,
        network: Network? = null,
    ): Flow<ConnectionState> = flow {
        emit(ConnectionState.Connecting)

        val pinned = identityStore.getPinnedDesktop()
        if (pinned == null) {
            emit(ConnectionState.Error("Not paired with any desktop"))
            return@flow
        }

        val clientIdentity = identityStore.getOrCreateClientIdentity()
        val sslContext = buildSslContext(
            keyManagers = arrayOf(PinnedClientKeyManager(identityStore)),
            trustManager = PinnedServerTrustManager(pinned.sha256Hex),
        )

        var socket: SSLSocket? = null
        var output: OutputStream? = null
        var cancelHandle: DisposableHandle? = null
        try {
            val activeSocket = openTlsSocket(
                sslContext = sslContext,
                host = host,
                port = port,
                network = network,
                connectTimeout = connectTimeoutMs,
                readTimeout = handshakeTimeoutMs,
            )
            socket = activeSocket
            cancelHandle = currentCoroutineContext().job.invokeOnCompletion {
                runCatching { activeSocket.close() }
            }

            val socketOutput = activeSocket.outputStream
            val input = activeSocket.inputStream
            output = socketOutput
            writeMutex.withLock {
                activeOutput = socketOutput
            }

            val hello = makeHello(
                channel = "control",
                sessionId = UUID.randomUUID().toString(),
                deviceId = clientIdentity.sha256Hex,
                deviceName = deviceNameProvider(),
            )
            send(hello)

            val serverHello = FrameCodec.read(input)
            if (serverHello.type != MessageTypes.HELLO) {
                throw ProtocolException("Expected server hello, got '${serverHello.type}'")
            }
            val hostName = serverHello.payload["device_name"]?.jsonPrimitive?.contentOrNull
                ?.takeIf { it.isNotBlank() }
                ?: pinned.hostName

            activeSocket.soTimeout = idleTimeoutMs
            emit(ConnectionState.Connected(hostName))

            while (currentCoroutineContext().isActive) {
                val frame = FrameCodec.read(input)
                when (frame.type) {
                    MessageTypes.PING -> send(makePong())
                    MessageTypes.PONG -> Unit
                    else -> onMessage(frame)
                }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (!currentCoroutineContext().isActive) {
                throw CancellationException("ControlClient connection cancelled", e)
            }
            emit(ConnectionState.Error(e.message ?: e::class.java.simpleName))
        } finally {
            cancelHandle?.dispose()
            withContext(NonCancellable) {
                writeMutex.withLock {
                    if (output != null && activeOutput === output) {
                        activeOutput = null
                    }
                }
                runCatching { socket?.close() }
            }
            if (currentCoroutineContext().isActive) {
                emit(ConnectionState.Disconnected)
            }
        }
    }.flowOn(Dispatchers.IO)

    suspend fun send(envelope: Envelope) {
        val frame = FrameCodec.encode(envelope)
        withContext(Dispatchers.IO) {
            writeMutex.withLock {
                val out = activeOutput ?: throw IOException("Not connected")
                out.write(frame)
                out.flush()
            }
        }
    }

    private class TofuCapturingTrustManager(
        private val capturedFp: AtomicReference<String?>,
    ) : X509TrustManager {
        override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) {
            throw CertificateException("Client authentication not supported by client TrustManager")
        }

        override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
            val leaf = chain?.firstOrNull()
                ?: throw CertificateException("Server presented an empty certificate chain")
            capturedFp.set(certSha256Hex(leaf.encoded))
        }

        override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
    }

    internal class PinnedClientKeyManager(
        private val identityStore: IdentityStore,
    ) : X509ExtendedKeyManager() {
        override fun getClientAliases(keyType: String?, issuers: Array<out Principal>?): Array<String>? =
            if (isEcKeyType(keyType)) arrayOf(IdentityStore.CLIENT_KEY_ALIAS) else null

        override fun chooseClientAlias(
            keyType: Array<out String>?,
            issuers: Array<out Principal>?,
            socket: Socket?,
        ): String? = if (keyType == null || keyType.any(::isEcKeyType)) {
            IdentityStore.CLIENT_KEY_ALIAS
        } else {
            null
        }

        override fun chooseEngineClientAlias(
            keyType: Array<out String>?,
            issuers: Array<out Principal>?,
            engine: SSLEngine?,
        ): String? = if (keyType == null || keyType.any(::isEcKeyType)) {
            IdentityStore.CLIENT_KEY_ALIAS
        } else {
            null
        }

        override fun getServerAliases(keyType: String?, issuers: Array<out Principal>?): Array<String>? = null

        override fun chooseServerAlias(
            keyType: String?,
            issuers: Array<out Principal>?,
            socket: Socket?,
        ): String? = null

        override fun chooseEngineServerAlias(
            keyType: String?,
            issuers: Array<out Principal>?,
            engine: SSLEngine?,
        ): String? = null

        override fun getCertificateChain(alias: String?): Array<X509Certificate>? =
            if (alias == IdentityStore.CLIENT_KEY_ALIAS) identityStore.getCertificateChain() else null

        override fun getPrivateKey(alias: String?): PrivateKey? =
            if (alias == IdentityStore.CLIENT_KEY_ALIAS) identityStore.getPrivateKey() else null

        private fun isEcKeyType(keyType: String?): Boolean =
            keyType != null && keyType.startsWith("EC", ignoreCase = true)
    }

    internal class PinnedServerTrustManager(
        expectedSha256Hex: String,
    ) : X509TrustManager {
        private val expected = expectedSha256Hex.lowercase(Locale.ROOT)

        override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) {
            throw CertificateException("Client authentication not supported by client TrustManager")
        }

        override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
            val leaf = chain?.firstOrNull()
                ?: throw CertificateException("Server presented an empty certificate chain")
            val actual = certSha256Hex(leaf.encoded)
            if (actual != expected) {
                throw CertificateException("Server certificate fingerprint mismatch")
            }
        }

        override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
    }

    companion object {
        const val TLS_PROTOCOL = "TLSv1.3"
        const val DEFAULT_CONNECT_TIMEOUT_MS = 3_000
        const val DEFAULT_HANDSHAKE_TIMEOUT_MS = 10_000
        const val DEFAULT_IDLE_TIMEOUT_MS = 90_000
        private const val MANUAL_CONFIRM_TIMEOUT_MS = 180_000

        internal fun buildSslContext(
            keyManagers: Array<KeyManager>?,
            trustManager: X509TrustManager,
        ): SSLContext = SSLContext.getInstance(TLS_PROTOCOL).apply {
            init(keyManagers, arrayOf<TrustManager>(trustManager), SecureRandom())
        }

        internal fun openTlsSocket(
            sslContext: SSLContext,
            host: String,
            port: Int,
            network: Network?,
            connectTimeout: Int,
            readTimeout: Int,
        ): SSLSocket {
            val address = resolvePreferredAddress(host, network)
            val rawSocket = network?.socketFactory?.createSocket() ?: Socket()
            try {
                rawSocket.connect(InetSocketAddress(address, port), connectTimeout)
                val sslSocket = sslContext.socketFactory.createSocket(
                    rawSocket,
                    host,
                    port,
                    true,
                ) as SSLSocket
                sslSocket.enabledProtocols = arrayOf(TLS_PROTOCOL)
                sslSocket.soTimeout = readTimeout
                sslSocket.startHandshake()
                return sslSocket
            } catch (e: Exception) {
                runCatching { rawSocket.close() }
                throw e
            }
        }

        internal fun resolvePreferredAddress(host: String, network: Network?): InetAddress {
            val addresses = if (network != null) {
                network.getAllByName(host)
            } else {
                InetAddress.getAllByName(host)
            }
            return addresses.firstOrNull { it is Inet4Address }
                ?: addresses.firstOrNull()
                ?: throw IOException("Unable to resolve host: $host")
        }

        internal fun defaultDeviceName(): String {
            val manufacturer = Build.MANUFACTURER?.trim().orEmpty()
            val model = Build.MODEL?.trim().orEmpty()
            return when {
                model.isBlank() -> "Android Device"
                manufacturer.isBlank() || model.startsWith(manufacturer, ignoreCase = true) -> model
                else -> "$manufacturer $model"
            }
        }
    }
}
