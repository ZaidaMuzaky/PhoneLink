package dev.phonelink.companion.net

import android.net.Network
import dev.phonelink.companion.protocol.FrameCodec
import dev.phonelink.companion.protocol.MessageTypes
import dev.phonelink.companion.protocol.ProtocolException
import dev.phonelink.companion.protocol.TransferFrame
import dev.phonelink.companion.protocol.TransferFrameCodec
import dev.phonelink.companion.protocol.makeHello
import dev.phonelink.companion.security.IdentityStore
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import java.io.Closeable
import java.io.IOException
import java.util.concurrent.atomic.AtomicBoolean
import javax.net.ssl.SSLSocket

interface TransferSession : Closeable {
    fun sendFrame(frame: TransferFrame)
    fun readFrame(): TransferFrame
    override fun close()
}

class TransferClient(
    private val identityStore: IdentityStore,
    private val deviceNameProvider: () -> String = { ControlClient.defaultDeviceName() },
    private val connectTimeoutMs: Int = ControlClient.DEFAULT_CONNECT_TIMEOUT_MS,
    private val handshakeTimeoutMs: Int = ControlClient.DEFAULT_HANDSHAKE_TIMEOUT_MS,
    private val idleTimeoutMs: Int = ControlClient.DEFAULT_IDLE_TIMEOUT_MS,
) {
    fun connect(transferId: String, network: Network? = null): Result<TransferSession> {
        val pinned = identityStore.getPinnedDesktop()
            ?: return Result.failure(IOException("Not paired with any desktop"))
        return connect(
            host = pinned.host,
            port = pinned.port,
            expectedServerSha256 = pinned.sha256Hex,
            transferId = transferId,
            network = network,
        )
    }

    fun connect(
        host: String,
        port: Int,
        expectedServerSha256: String,
        transferId: String,
        network: Network? = null,
    ): Result<TransferSession> {
        val clientIdentity = runCatching { identityStore.getOrCreateClientIdentity() }
            .getOrElse { return Result.failure(it) }

        var socket: SSLSocket? = null
        return try {
            val sslContext = ControlClient.buildSslContext(
                keyManagers = arrayOf(ControlClient.PinnedClientKeyManager(identityStore)),
                trustManager = ControlClient.PinnedServerTrustManager(expectedServerSha256),
            )
            val connected = ControlClient.openTlsSocket(
                sslContext = sslContext,
                host = host,
                port = port,
                network = network,
                connectTimeout = connectTimeoutMs,
                readTimeout = handshakeTimeoutMs,
            )
            socket = connected
            connected.tcpNoDelay = true

            val hello = makeHello(
                channel = "transfer",
                sessionId = transferId,
                deviceId = clientIdentity.sha256Hex,
                deviceName = deviceNameProvider(),
            )
            val out = connected.outputStream
            out.write(FrameCodec.encode(hello))
            out.flush()

            val serverHello = FrameCodec.read(connected.inputStream)
            if (serverHello.type != MessageTypes.HELLO) {
                throw ProtocolException(
                    "Expected server hello on transfer channel, got '${serverHello.type}'",
                )
            }
            val serverChannel = serverHello.payload["channel"]?.jsonPrimitive?.contentOrNull
            if (serverChannel != "transfer") {
                throw ProtocolException(
                    "Expected server hello channel 'transfer', got '$serverChannel'",
                )
            }
            val serverSessionId = serverHello.payload["session_id"]?.jsonPrimitive?.contentOrNull
            if (serverSessionId != transferId) {
                throw ProtocolException(
                    "Expected server hello session_id '$transferId', got '$serverSessionId'",
                )
            }

            connected.soTimeout = idleTimeoutMs
            Result.success(SocketTransferSession(connected))
        } catch (e: Exception) {
            runCatching { socket?.close() }
            Result.failure(e)
        }
    }

    private class SocketTransferSession(
        private val socket: SSLSocket,
    ) : TransferSession {
        private val input = socket.inputStream
        private val output = socket.outputStream
        private val writeLock = Any()
        private val closed = AtomicBoolean(false)

        override fun sendFrame(frame: TransferFrame) {
            val encoded = TransferFrameCodec.encode(frame)
            synchronized(writeLock) {
                if (closed.get()) {
                    throw IOException("TransferSession is closed")
                }
                output.write(encoded)
                output.flush()
            }
        }

        override fun readFrame(): TransferFrame {
            if (closed.get()) {
                throw IOException("TransferSession is closed")
            }
            return TransferFrameCodec.read(input)
        }

        override fun close() {
            if (!closed.compareAndSet(false, true)) {
                return
            }
            runCatching { socket.close() }
        }
    }
}
