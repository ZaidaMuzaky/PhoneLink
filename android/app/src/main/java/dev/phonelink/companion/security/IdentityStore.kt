package dev.phonelink.companion.security

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyInfo
import android.security.keystore.KeyProperties
import android.util.Base64
import java.math.BigInteger
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.MessageDigest
import java.security.PrivateKey
import java.security.SecureRandom
import java.security.cert.X509Certificate
import java.security.spec.ECGenParameterSpec
import java.util.Date
import java.util.Locale
import javax.security.auth.x500.X500Principal

internal fun supportsTlsClientSigning(digests: Array<String>): Boolean =
    digests.contains(KeyProperties.DIGEST_NONE) && digests.contains(KeyProperties.DIGEST_SHA256)

data class ClientIdentity(
    val alias: String,
    val certificate: X509Certificate,
    val certPem: String,
    val sha256Hex: String,
)

data class PinnedDesktop(
    val host: String,
    val port: Int,
    val hostName: String,
    val sha256Hex: String,
)

fun certSha256Hex(derBytes: ByteArray): String {
    val digest = MessageDigest.getInstance("SHA-256").digest(derBytes)
    return digest.joinToString(separator = "") { b ->
        String.format(Locale.ROOT, "%02x", b.toInt() and 0xFF)
    }
}

fun derToPem(derBytes: ByteArray): String {
    val b64 = Base64.encodeToString(derBytes, Base64.NO_WRAP)
    val body = b64.chunked(64).joinToString(separator = "\n")
    return "-----BEGIN CERTIFICATE-----\n$body\n-----END CERTIFICATE-----\n"
}

class IdentityStore(context: Context) {

    private val prefs = context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    @Synchronized
    fun getOrCreateClientIdentity(): ClientIdentity {
        val keyStore = loadAndroidKeyStore()
        if (!keyStore.containsAlias(CLIENT_KEY_ALIAS)) {
            generateClientKeyPair()
        } else if (!existingKeySupportsTlsSigning(keyStore)) {
            runCatching { keyStore.deleteEntry(CLIENT_KEY_ALIAS) }
            clearPairing()
            generateClientKeyPair()
        }
        val cert = keyStore.getCertificate(CLIENT_KEY_ALIAS) as? X509Certificate
            ?: throw IllegalStateException("AndroidKeyStore missing X509Certificate for '$CLIENT_KEY_ALIAS'")
        val der = cert.encoded
        return ClientIdentity(
            alias = CLIENT_KEY_ALIAS,
            certificate = cert,
            certPem = derToPem(der),
            sha256Hex = certSha256Hex(der),
        )
    }

    fun getPrivateKey(): PrivateKey {
        val keyStore = loadAndroidKeyStore()
        return keyStore.getKey(CLIENT_KEY_ALIAS, null) as? PrivateKey
            ?: throw IllegalStateException("AndroidKeyStore missing PrivateKey for '$CLIENT_KEY_ALIAS'")
    }

    fun getCertificateChain(): Array<X509Certificate> {
        val keyStore = loadAndroidKeyStore()
        val rawChain = keyStore.getCertificateChain(CLIENT_KEY_ALIAS)
            ?: throw IllegalStateException("AndroidKeyStore missing certificate chain for '$CLIENT_KEY_ALIAS'")
        return rawChain.map { it as X509Certificate }.toTypedArray()
    }

    fun getPinnedDesktop(): PinnedDesktop? {
        val host = prefs.getString(KEY_DESKTOP_HOST, null) ?: return null
        val port = prefs.getInt(KEY_DESKTOP_PORT, -1)
        val hostName = prefs.getString(KEY_DESKTOP_HOST_NAME, null) ?: return null
        val sha256Hex = prefs.getString(KEY_DESKTOP_SHA256, null) ?: return null
        if (host.isBlank() || port !in 1..65535 || sha256Hex.length != 64) {
            return null
        }
        return PinnedDesktop(
            host = host,
            port = port,
            hostName = hostName,
            sha256Hex = sha256Hex.lowercase(Locale.ROOT),
        )
    }

    fun pinDesktop(host: String, port: Int, hostName: String, sha256Hex: String) {
        val normalizedFp = sha256Hex.lowercase(Locale.ROOT)
        require(host.isNotBlank()) { "host must be non-empty" }
        require(port in 1..65535) { "port must be in 1..65535" }
        require(normalizedFp.length == 64) { "sha256Hex must be 64 hex chars" }

        prefs.edit()
            .putString(KEY_DESKTOP_HOST, host)
            .putInt(KEY_DESKTOP_PORT, port)
            .putString(KEY_DESKTOP_HOST_NAME, hostName)
            .putString(KEY_DESKTOP_SHA256, normalizedFp)
            .apply()
    }

    fun updateDesktopAddress(host: String, port: Int) {
        if (!isPaired()) return
        require(host.isNotBlank()) { "host must be non-empty" }
        require(port in 1..65535) { "port must be in 1..65535" }
        prefs.edit()
            .putString(KEY_DESKTOP_HOST, host)
            .putInt(KEY_DESKTOP_PORT, port)
            .apply()
    }

    fun clearPairing() {
        prefs.edit()
            .remove(KEY_DESKTOP_HOST)
            .remove(KEY_DESKTOP_PORT)
            .remove(KEY_DESKTOP_HOST_NAME)
            .remove(KEY_DESKTOP_SHA256)
            .apply()
    }

    fun isPaired(): Boolean = getPinnedDesktop() != null

    private fun loadAndroidKeyStore(): KeyStore =
        KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }

    private fun existingKeySupportsTlsSigning(keyStore: KeyStore): Boolean {
        val privateKey = runCatching {
            keyStore.getKey(CLIENT_KEY_ALIAS, null) as? PrivateKey
        }.getOrNull() ?: return false
        val keyInfo = runCatching {
            KeyFactory.getInstance(privateKey.algorithm, ANDROID_KEYSTORE)
                .getKeySpec(privateKey, KeyInfo::class.java)
        }.getOrNull() ?: return false
        return supportsTlsClientSigning(keyInfo.digests)
    }

    private fun generateClientKeyPair() {
        val nowMs = System.currentTimeMillis()
        val notBefore = Date(nowMs - CLOCK_SKEW_MS)
        val notAfter = Date(nowMs + CERT_VALIDITY_MS)
        val serial = BigInteger(64, SecureRandom()).abs().max(BigInteger.ONE)

        val spec = KeyGenParameterSpec.Builder(CLIENT_KEY_ALIAS, KeyProperties.PURPOSE_SIGN)
            .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
            .setDigests(
                KeyProperties.DIGEST_NONE,
                KeyProperties.DIGEST_SHA256,
                KeyProperties.DIGEST_SHA384,
                KeyProperties.DIGEST_SHA512,
            )
            .setCertificateSubject(X500Principal("CN=PhoneLink Android Client"))
            .setCertificateSerialNumber(serial)
            .setCertificateNotBefore(notBefore)
            .setCertificateNotAfter(notAfter)
            .build()

        val kpg = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, ANDROID_KEYSTORE)
        kpg.initialize(spec)
        kpg.generateKeyPair()
    }

    companion object {
        const val ANDROID_KEYSTORE = "AndroidKeyStore"
        const val CLIENT_KEY_ALIAS = "phonelink_client"

        private const val PREFS_NAME = "phonelink_identity"
        private const val KEY_DESKTOP_HOST = "desktop_host"
        private const val KEY_DESKTOP_PORT = "desktop_port"
        private const val KEY_DESKTOP_HOST_NAME = "desktop_host_name"
        private const val KEY_DESKTOP_SHA256 = "desktop_sha256"

        private const val CLOCK_SKEW_MS = 5L * 60L * 1000L
        private const val CERT_VALIDITY_MS = 10L * 365L * 24L * 60L * 60L * 1000L
    }
}
