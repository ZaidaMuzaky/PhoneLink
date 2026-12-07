package dev.phonelink.companion

import android.security.keystore.KeyProperties
import dev.phonelink.companion.security.supportsTlsClientSigning
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class IdentityStoreTest {

    @Test
    fun supportsTlsClientSigningRequiresNoneAndSha256Digests() {
        assertFalse(
            supportsTlsClientSigning(
                arrayOf(
                    KeyProperties.DIGEST_SHA256,
                    KeyProperties.DIGEST_SHA384,
                    KeyProperties.DIGEST_SHA512,
                ),
            ),
        )
        assertFalse(supportsTlsClientSigning(arrayOf(KeyProperties.DIGEST_NONE)))
        assertTrue(
            supportsTlsClientSigning(
                arrayOf(
                    KeyProperties.DIGEST_NONE,
                    KeyProperties.DIGEST_SHA256,
                    KeyProperties.DIGEST_SHA384,
                    KeyProperties.DIGEST_SHA512,
                ),
            ),
        )
    }
}
