package dev.phonelink.companion

import dev.phonelink.companion.security.PairingPayload
import dev.phonelink.companion.security.deriveVerificationCode
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PairingPayloadTest {

    private fun loadVectorsText(): String {
        val stream = javaClass.classLoader?.getResourceAsStream("pairing_payload.json")
        assertNotNull("pairing_payload.json must be on test classpath", stream)
        return stream!!.bufferedReader(Charsets.UTF_8).use { it.readText() }
    }

    @Test
    fun validPayloadsParseExactly() {
        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject
        val valid = root.getValue("valid").jsonArray
        assertEquals(2, valid.size)

        for (item in valid) {
            val obj = item.jsonObject
            val name = obj.getValue("name").jsonPrimitive.content
            val rawJson = obj.getValue("raw_json").jsonPrimitive.content
            val expected = obj.getValue("payload").jsonObject

            val result = PairingPayload.parse(rawJson)
            assertTrue("Expected valid payload for '$name', got: ${result.exceptionOrNull()}", result.isSuccess)

            val parsed = result.getOrThrow()
            assertEquals(expected.getValue("v").jsonPrimitive.int, parsed.v)
            assertEquals(
                expected.getValue("ips").jsonArray.map { it.jsonPrimitive.content },
                parsed.ips,
            )
            assertEquals(expected.getValue("port").jsonPrimitive.int, parsed.port)
            assertEquals(expected.getValue("token").jsonPrimitive.content, parsed.token)
            assertEquals(expected.getValue("cert_sha256").jsonPrimitive.content, parsed.certSha256)
            assertEquals(expected.getValue("host").jsonPrimitive.content, parsed.host)
        }
    }

    @Test
    fun invalidPayloadsReturnFailure() {
        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject
        val invalid = root.getValue("invalid").jsonArray
        assertEquals(5, invalid.size)

        for (item in invalid) {
            val obj = item.jsonObject
            val name = obj.getValue("name").jsonPrimitive.content
            val rawJson = obj.getValue("raw_json").jsonPrimitive.content

            val result = PairingPayload.parse(rawJson)
            assertTrue("Expected failure for invalid payload '$name'", result.isFailure)
        }
    }

    @Test
    fun sasVectorsMatchCanonicalFormula() {
        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject
        val vectors = root.getValue("sas_vectors").jsonArray
        assertEquals(3, vectors.size)

        for (item in vectors) {
            val obj = item.jsonObject
            val desktopFp = obj.getValue("desktop_fp").jsonPrimitive.content
            val clientFp = obj.getValue("client_fp").jsonPrimitive.content
            val expectedCode = obj.getValue("expected_code").jsonPrimitive.content

            val actualCode = deriveVerificationCode(desktopFp, clientFp)
            assertEquals(expectedCode, actualCode)
        }
    }
}
