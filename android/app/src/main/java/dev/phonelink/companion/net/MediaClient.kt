package dev.phonelink.companion.net

import android.net.Network
import dev.phonelink.companion.protocol.FrameCodec
import dev.phonelink.companion.protocol.MediaFrame
import dev.phonelink.companion.protocol.MediaFrameCodec
import dev.phonelink.companion.protocol.MessageTypes
import dev.phonelink.companion.protocol.ProtocolException
import dev.phonelink.companion.protocol.makeHello
import dev.phonelink.companion.security.IdentityStore
import java.io.Closeable
import java.io.IOException
import java.util.ArrayDeque
import java.util.UUID
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicLong
import java.util.concurrent.locks.ReentrantLock
import javax.net.ssl.SSLSocket
import kotlin.concurrent.withLock

internal data class EnqueueResult(
    val enqueued: Boolean,
    val droppedNonConfig: Boolean,
)

internal class MediaFrameQueue(
    private val capacity: Int = MediaClient.DEFAULT_QUEUE_CAPACITY,
) {
    init {
        require(capacity > 0) { "capacity must be > 0, got $capacity" }
    }

    private val lock = ReentrantLock()
    private val notEmpty = lock.newCondition()
    private val queue = ArrayDeque<MediaFrame>(capacity)
    private var closed = false

    fun enqueue(frame: MediaFrame): EnqueueResult = lock.withLock {
        if (closed) {
            return EnqueueResult(enqueued = false, droppedNonConfig = false)
        }
        val isConfig = (frame.flags and MediaFrameCodec.FLAG_CONFIG) != 0
        val isKeyframe = (frame.flags and MediaFrameCodec.FLAG_KEYFRAME) != 0

        if (queue.size < capacity) {
            queue.addLast(frame)
            notEmpty.signal()
            return EnqueueResult(enqueued = true, droppedNonConfig = false)
        }

        if (isConfig) {
            val dropped = removeOldestNonConfigLocked()
            if (!dropped && queue.isNotEmpty()) {
                queue.removeFirst()
            }
            queue.addLast(frame)
            notEmpty.signal()
            return EnqueueResult(enqueued = true, droppedNonConfig = dropped)
        }

        val dropped = dropAllNonConfigLocked()
        if (isKeyframe && queue.size < capacity) {
            queue.addLast(frame)
            notEmpty.signal()
            return EnqueueResult(enqueued = true, droppedNonConfig = dropped)
        }
        EnqueueResult(enqueued = false, droppedNonConfig = true)
    }

    fun take(): MediaFrame? = lock.withLock {
        while (queue.isEmpty() && !closed) {
            try {
                notEmpty.await()
            } catch (_: InterruptedException) {
                return null
            }
        }
        if (closed || queue.isEmpty()) {
            return null
        }
        queue.removeFirst()
    }

    fun size(): Int = lock.withLock { queue.size }

    fun close() {
        lock.withLock {
            closed = true
            queue.clear()
            notEmpty.signalAll()
        }
    }

    private fun removeOldestNonConfigLocked(): Boolean {
        val iterator = queue.iterator()
        while (iterator.hasNext()) {
            val item = iterator.next()
            if ((item.flags and MediaFrameCodec.FLAG_CONFIG) == 0) {
                iterator.remove()
                return true
            }
        }
        return false
    }

    private fun dropAllNonConfigLocked(): Boolean {
        var dropped = false
        val iterator = queue.iterator()
        while (iterator.hasNext()) {
            val item = iterator.next()
            if ((item.flags and MediaFrameCodec.FLAG_CONFIG) == 0) {
                iterator.remove()
                dropped = true
            }
        }
        return dropped
    }
}

class MediaClient(
    private val identityStore: IdentityStore,
    private val deviceNameProvider: () -> String = { ControlClient.defaultDeviceName() },
    private val onKeyframeNeeded: () -> Unit = {},
    private val onError: (Throwable) -> Unit = {},
    private val connectTimeoutMs: Int = ControlClient.DEFAULT_CONNECT_TIMEOUT_MS,
    private val handshakeTimeoutMs: Int = ControlClient.DEFAULT_HANDSHAKE_TIMEOUT_MS,
    queueCapacity: Int = DEFAULT_QUEUE_CAPACITY,
) : Closeable {

    private val frameQueue = MediaFrameQueue(queueCapacity)
    private val closed = AtomicBoolean(false)
    private val lastKeyframeRequestMs = AtomicLong(0L)

    @Volatile
    private var activeSocket: SSLSocket? = null

    @Volatile
    private var writerThread: Thread? = null

    fun connect(network: Network? = null): Result<Unit> {
        val pinned = identityStore.getPinnedDesktop()
            ?: return Result.failure(IOException("Not paired with any desktop"))
        return connect(pinned.host, pinned.port, pinned.sha256Hex, network)
    }

    fun connect(
        host: String,
        port: Int,
        expectedServerSha256: String,
        network: Network? = null,
    ): Result<Unit> {
        if (closed.get()) {
            return Result.failure(IOException("MediaClient is closed"))
        }

        val clientIdentity = runCatching { identityStore.getOrCreateClientIdentity() }
            .getOrElse { return Result.failure(it) }

        val sslContext = ControlClient.buildSslContext(
            keyManagers = arrayOf(ControlClient.PinnedClientKeyManager(identityStore)),
            trustManager = ControlClient.PinnedServerTrustManager(expectedServerSha256),
        )

        var socket: SSLSocket? = null
        return try {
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

            val out = connected.outputStream
            val hello = makeHello(
                channel = "media",
                sessionId = UUID.randomUUID().toString(),
                deviceId = clientIdentity.sha256Hex,
                deviceName = deviceNameProvider(),
            )
            out.write(FrameCodec.encode(hello))
            out.flush()

            val serverHello = FrameCodec.read(connected.inputStream)
            if (serverHello.type != MessageTypes.HELLO) {
                throw ProtocolException("Expected server hello on media channel, got '${serverHello.type}'")
            }

            if (closed.get()) {
                runCatching { connected.close() }
                return Result.failure(IOException("MediaClient was closed during connect"))
            }

            connected.soTimeout = 0
            activeSocket = connected
            startWriterThread(connected)
            Result.success(Unit)
        } catch (e: Exception) {
            runCatching { socket?.close() }
            Result.failure(e)
        }
    }

    fun enqueue(frame: MediaFrame): Boolean {
        if (closed.get()) {
            return false
        }
        val result = frameQueue.enqueue(frame)
        if (result.droppedNonConfig) {
            maybeRequestKeyframe()
        }
        return result.enqueued
    }

    override fun close() {
        if (!closed.compareAndSet(false, true)) {
            return
        }
        frameQueue.close()
        val socket = activeSocket
        activeSocket = null
        runCatching { socket?.close() }
        val writer = writerThread
        writerThread = null
        if (writer != null && Thread.currentThread() !== writer) {
            writer.interrupt()
        }
    }

    private fun startWriterThread(socket: SSLSocket) {
        val thread = Thread(
            {
                val output = socket.outputStream
                try {
                    while (!closed.get()) {
                        val frame = frameQueue.take() ?: break
                        val encoded = MediaFrameCodec.encode(frame)
                        output.write(encoded)
                        output.flush()
                    }
                } catch (e: Exception) {
                    if (!closed.get()) {
                        close()
                        onError(e)
                    }
                }
            },
            "phonelink-media-writer",
        ).apply {
            isDaemon = true
        }
        writerThread = thread
        thread.start()
    }

    private fun maybeRequestKeyframe() {
        val now = System.currentTimeMillis()
        val last = lastKeyframeRequestMs.get()
        if (now - last >= KEYFRAME_REQUEST_COOLDOWN_MS && lastKeyframeRequestMs.compareAndSet(last, now)) {
            onKeyframeNeeded()
        }
    }

    companion object {
        const val DEFAULT_QUEUE_CAPACITY = 8
        private const val KEYFRAME_REQUEST_COOLDOWN_MS = 500L
    }
}
