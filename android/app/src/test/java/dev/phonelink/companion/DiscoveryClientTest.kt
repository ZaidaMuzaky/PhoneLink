package dev.phonelink.companion

import dev.phonelink.companion.net.safeExecutor
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

class DiscoveryClientTest {

    @Test
    fun safeExecutorRunsActiveTasksAndSwallowsShutdownRejections() {
        val delegate = Executors.newSingleThreadExecutor()
        val executor = safeExecutor(delegate)

        val latch = CountDownLatch(1)
        executor.execute { latch.countDown() }
        assertTrue(latch.await(2, TimeUnit.SECONDS))

        delegate.shutdownNow()
        // Must not throw RejectedExecutionException even after delegate executor terminates.
        executor.execute { }
    }
}
