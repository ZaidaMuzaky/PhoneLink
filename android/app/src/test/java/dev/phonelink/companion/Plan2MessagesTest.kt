package dev.phonelink.companion

import dev.phonelink.companion.protocol.AppFilterEntryPayload
import dev.phonelink.companion.protocol.DeviceStatusPayload
import dev.phonelink.companion.protocol.FrameCodec
import dev.phonelink.companion.protocol.LockStatePayload
import dev.phonelink.companion.protocol.MediaActionPayload
import dev.phonelink.companion.protocol.MediaMetadataPayload
import dev.phonelink.companion.protocol.MessageTypes
import dev.phonelink.companion.protocol.NotificationAppsPayload
import dev.phonelink.companion.protocol.NotificationDismissPayload
import dev.phonelink.companion.protocol.NotificationFilterUpdatePayload
import dev.phonelink.companion.protocol.NotificationItemPayload
import dev.phonelink.companion.protocol.NotificationPostPayload
import dev.phonelink.companion.protocol.NotificationReplyPayload
import dev.phonelink.companion.protocol.NotificationSyncPayload
import dev.phonelink.companion.protocol.ProtocolException
import dev.phonelink.companion.protocol.QuickTogglePayload
import dev.phonelink.companion.protocol.QuickToggleStatePayload
import dev.phonelink.companion.protocol.makeHello
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.fail
import org.junit.Test
import java.io.ByteArrayInputStream

class Plan2MessagesTest {

    private fun loadVectorsText(): String {
        val stream = javaClass.classLoader?.getResourceAsStream("control_frames.json")
        assertNotNull("control_frames.json must be on test classpath", stream)
        return stream!!.bufferedReader(Charsets.UTF_8).use { it.readText() }
    }

    private fun ByteArray.toLowerHex(): String =
        joinToString(separator = "") { b -> "%02x".format(b.toInt() and 0xFF) }

    private fun String.hexToBytes(): ByteArray =
        ByteArray(length / 2) { index ->
            substring(index * 2, index * 2 + 2).toInt(16).toByte()
        }

    @Test
    fun messageTypesAndHelloCapabilitiesMatchPlan2() {
        assertEquals("device_status", MessageTypes.DEVICE_STATUS)
        assertEquals("lock_state", MessageTypes.LOCK_STATE)
        assertEquals("quick_toggle", MessageTypes.QUICK_TOGGLE)
        assertEquals("quick_toggle_state", MessageTypes.QUICK_TOGGLE_STATE)
        assertEquals("media_metadata", MessageTypes.MEDIA_METADATA)
        assertEquals("media_action", MessageTypes.MEDIA_ACTION)
        assertEquals("notification_sync", MessageTypes.NOTIFICATION_SYNC)
        assertEquals("notification_post", MessageTypes.NOTIFICATION_POST)
        assertEquals("notification_dismiss", MessageTypes.NOTIFICATION_DISMISS)
        assertEquals("notification_reply", MessageTypes.NOTIFICATION_REPLY)
        assertEquals("notification_apps", MessageTypes.NOTIFICATION_APPS)
        assertEquals("notification_filter_update", MessageTypes.NOTIFICATION_FILTER_UPDATE)

        val hello = makeHello(
            channel = "control",
            sessionId = "s1",
            deviceId = "d1",
            deviceName = "Xiaomi 12",
        )
        val caps = hello.payload.getValue("capabilities").jsonArray.map { it.jsonPrimitive.content }
        assertEquals(
            listOf("notifications", "device_status", "quick_toggles", "media", "screen", "files", "clipboard", "photos", "sms", "calls"),
            caps,
        )
    }

    @Test
    fun allPlan2VectorsEncodeAndRoundTripExactBytes() {
        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject
        val vectors = root.getValue("valid").jsonArray.associateBy {
            it.jsonObject.getValue("name").jsonPrimitive.content
        }

        fun verifyVector(
            name: String,
            roundTrip: (kotlinx.serialization.json.JsonObject, String, Long) -> dev.phonelink.companion.protocol.Envelope,
        ) {
            val entry = vectors.getValue(name).jsonObject
            val msgObj = entry.getValue("message").jsonObject
            val id = msgObj.getValue("id").jsonPrimitive.content
            val ts = msgObj.getValue("ts").jsonPrimitive.long
            val payloadObj = msgObj.getValue("payload").jsonObject
            val expectedHex = entry.getValue("frame_hex").jsonPrimitive.content

            val decodedFrame = FrameCodec.read(ByteArrayInputStream(expectedHex.hexToBytes()))
            assertEquals("Vector '$name' payload mismatch", payloadObj, decodedFrame.payload)
            val rebuiltEnvelope = roundTrip(decodedFrame.payload, id, ts)
            assertEquals("Vector '$name' frame hex mismatch", expectedHex, FrameCodec.encode(rebuiltEnvelope).toLowerHex())
        }

        verifyVector("device_status") { p, id, ts ->
            val parsed = DeviceStatusPayload.fromJsonObject(p)
            assertEquals("Home · 5GHz", parsed.wifiSsid)
            parsed.toEnvelope(id = id, ts = ts)
        }
        verifyVector("lock_state") { p, id, ts ->
            LockStatePayload.fromJsonObject(p).toEnvelope(id = id, ts = ts)
        }
        verifyVector("quick_toggle") { p, id, ts ->
            QuickTogglePayload.fromJsonObject(p).toEnvelope(id = id, ts = ts)
        }
        verifyVector("quick_toggle_state") { p, id, ts ->
            QuickToggleStatePayload.fromJsonObject(p).toEnvelope(id = id, ts = ts)
        }
        verifyVector("media_metadata") { p, id, ts ->
            val parsed = MediaMetadataPayload.fromJsonObject(p)
            assertEquals("夜に駆ける", parsed.title)
            parsed.toEnvelope(id = id, ts = ts)
        }
        verifyVector("media_action") { p, id, ts ->
            MediaActionPayload.fromJsonObject(p).toEnvelope(id = id, ts = ts)
        }
        verifyVector("notification_sync") { p, id, ts ->
            val parsed = NotificationSyncPayload.fromJsonObject(p)
            assertEquals("Dinner at 7? 🍜", parsed.notifications.first().body)
            parsed.toEnvelope(id = id, ts = ts)
        }
        verifyVector("notification_post") { p, id, ts ->
            NotificationPostPayload.fromJsonObject(p).toEnvelope(id = id, ts = ts)
        }
        verifyVector("notification_dismiss") { p, id, ts ->
            NotificationDismissPayload.fromJsonObject(p).toEnvelope(id = id, ts = ts)
        }
        verifyVector("notification_reply") { p, id, ts ->
            NotificationReplyPayload.fromJsonObject(p).toEnvelope(id = id, ts = ts)
        }
        verifyVector("notification_apps") { p, id, ts ->
            val parsed = NotificationAppsPayload.fromJsonObject(p)
            assertEquals(2, parsed.apps.size)
            parsed.toEnvelope(id = id, ts = ts)
        }
        verifyVector("notification_filter_update") { p, id, ts ->
            NotificationFilterUpdatePayload.fromJsonObject(p).toEnvelope(id = id, ts = ts)
        }
    }

    @Test
    fun filterUpdateSortsOverrideKeysAlphabeticallyAndMediaInactiveWorks() {
        val unsorted = NotificationFilterUpdatePayload(
            defaultAllow = true,
            overrides = linkedMapOf(
                "com.whatsapp" to true,
                "com.instagram.android" to false,
            ),
        )
        val keys = unsorted.toJsonObject().getValue("overrides").jsonObject.keys.toList()
        assertEquals(listOf("com.instagram.android", "com.whatsapp"), keys)

        assertEquals(false, MediaMetadataPayload.INACTIVE.active)
        assertEquals("none", MediaMetadataPayload.INACTIVE.playbackState)
    }

    @Test
    fun invalidPayloadsThrowProtocolException() {
        val badPayloads = listOf(
            {
                NotificationItemPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"key":"  ","package_name":"com.a","post_time":1}""").jsonObject,
                )
            },
            {
                DeviceStatusPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"battery_pct":150,"charging":false,"wifi_connected":true,"wifi_signal":2,"dnd_enabled":false,"ringer_mode":"normal"}""",
                    ).jsonObject,
                )
            },
            {
                DeviceStatusPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"battery_pct":50,"charging":false,"wifi_connected":true,"wifi_signal":2,"dnd_enabled":false,"ringer_mode":"loud"}""",
                    ).jsonObject,
                )
            },
            {
                QuickTogglePayload.fromJsonObject(
                    Json.parseToJsonElement("""{"target":"dnd","value":"silent"}""").jsonObject,
                )
            },
            {
                NotificationDismissPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"key":"","source":"desktop"}""").jsonObject,
                )
            },
        )

        for (block in badPayloads) {
            try {
                block()
                fail("Expected ProtocolException")
            } catch (_: ProtocolException) {
                // Expected
            }
        }
    }

    @Suppress("unused")
    private fun unusedTypeRefs() {
        AppFilterEntryPayload("com.a", "A", true, "")
    }
}
