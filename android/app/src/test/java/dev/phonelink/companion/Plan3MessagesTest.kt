package dev.phonelink.companion

import dev.phonelink.companion.protocol.Envelope
import dev.phonelink.companion.protocol.FrameCodec
import dev.phonelink.companion.protocol.InputEventPayload
import dev.phonelink.companion.protocol.MessageTypes
import dev.phonelink.companion.protocol.Plan3Limits
import dev.phonelink.companion.protocol.ProtocolException
import dev.phonelink.companion.protocol.RequestKeyframePayload
import dev.phonelink.companion.protocol.ScreenConfigPayload
import dev.phonelink.companion.protocol.ScreenStartPayload
import dev.phonelink.companion.protocol.ScreenStopPayload
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.ByteArrayInputStream

class Plan3MessagesTest {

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
    fun messageTypesMatchPlan3() {
        assertEquals("screen_start", MessageTypes.SCREEN_START)
        assertEquals("screen_stop", MessageTypes.SCREEN_STOP)
        assertEquals("screen_config", MessageTypes.SCREEN_CONFIG)
        assertEquals("request_keyframe", MessageTypes.REQUEST_KEYFRAME)
        assertEquals("input_event", MessageTypes.INPUT_EVENT)
        assertEquals(10_000, Plan3Limits.NORM_COORD_MAX)
        assertEquals(512, Plan3Limits.MAX_TEXT_INPUT_CHARS)
    }

    @Test
    fun allPlan3VectorsEncodeAndRoundTripExactBytes() {
        val root = Json.parseToJsonElement(loadVectorsText()).jsonObject
        val vectors = root.getValue("valid").jsonArray.associateBy {
            it.jsonObject.getValue("name").jsonPrimitive.content
        }

        fun verifyVector(
            name: String,
            roundTrip: (JsonObject, String, Long) -> Envelope,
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
            assertEquals(
                "Vector '$name' frame hex mismatch",
                expectedHex,
                FrameCodec.encode(rebuiltEnvelope).toLowerHex(),
            )
        }

        verifyVector("screen_start") { p, id, ts ->
            val parsed = ScreenStartPayload.fromJsonObject(p)
            assertEquals(1080, parsed.maxSize)
            assertEquals(30, parsed.fps)
            assertEquals(4_000_000, parsed.bitrateBps)
            parsed.toEnvelope(id = id, ts = ts)
        }
        verifyVector("screen_stop") { p, id, ts ->
            val parsed = ScreenStopPayload.fromJsonObject(p)
            assertEquals("user_stopped", parsed.reason)
            parsed.toEnvelope(id = id, ts = ts)
        }
        verifyVector("screen_config") { p, id, ts ->
            val parsed = ScreenConfigPayload.fromJsonObject(p)
            assertTrue(parsed.active)
            assertEquals(720, parsed.width)
            assertEquals(1600, parsed.height)
            assertEquals(0, parsed.rotation)
            assertTrue(parsed.accessibilityEnabled)
            assertEquals("streaming", parsed.state)
            assertEquals("", parsed.reason)
            parsed.toEnvelope(id = id, ts = ts)
        }
        verifyVector("request_keyframe") { p, id, ts ->
            RequestKeyframePayload.fromJsonObject(p).toEnvelope(id = id, ts = ts)
        }
        verifyVector("input_event_tap") { p, id, ts ->
            InputEventPayload.fromJsonObject(p).toEnvelope(id = id, ts = ts)
        }
        verifyVector("input_event_swipe") { p, id, ts ->
            InputEventPayload.fromJsonObject(p).toEnvelope(id = id, ts = ts)
        }
        verifyVector("input_event_scroll") { p, id, ts ->
            InputEventPayload.fromJsonObject(p).toEnvelope(id = id, ts = ts)
        }
        verifyVector("input_event_nav_action") { p, id, ts ->
            InputEventPayload.fromJsonObject(p).toEnvelope(id = id, ts = ts)
        }
        verifyVector("input_event_text_input") { p, id, ts ->
            val parsed = InputEventPayload.fromJsonObject(p)
            assertEquals("Hello 你好", parsed.text)
            assertEquals("", parsed.key)
            parsed.toEnvelope(id = id, ts = ts)
        }

        assertFalse(ScreenConfigPayload.IDLE.active)
        assertEquals("idle", ScreenConfigPayload.IDLE.state)
    }

    @Test
    fun invalidPlan3PayloadsThrowProtocolException() {
        val badCases: List<Pair<String, () -> Unit>> = listOf(
            "screen_start max_size low" to {
                ScreenStartPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"max_size":359,"fps":30,"bitrate_bps":1000000}""").jsonObject,
                )
            },
            "screen_start max_size float" to {
                ScreenStartPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"max_size":1080.0,"fps":30,"bitrate_bps":1000000}""").jsonObject,
                )
            },
            "screen_start max_size bool" to {
                ScreenStartPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"max_size":true,"fps":30,"bitrate_bps":1000000}""").jsonObject,
                )
            },
            "screen_start fps high" to {
                ScreenStartPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"max_size":1080,"fps":61,"bitrate_bps":1000000}""").jsonObject,
                )
            },
            "screen_start bitrate high" to {
                ScreenStartPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"max_size":1080,"fps":30,"bitrate_bps":12000001}""").jsonObject,
                )
            },
            "screen_stop bad reason" to {
                ScreenStopPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"reason":"invalid"}""").jsonObject,
                )
            },
            "screen_config bad rotation" to {
                ScreenConfigPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"active":true,"width":720,"height":1600,"rotation":45,"accessibility_enabled":true,"state":"streaming","reason":""}""",
                    ).jsonObject,
                )
            },
            "screen_config bad state" to {
                ScreenConfigPayload.fromJsonObject(
                    Json.parseToJsonElement(
                        """{"active":true,"width":720,"height":1600,"rotation":0,"accessibility_enabled":true,"state":"bogus","reason":""}""",
                    ).jsonObject,
                )
            },
            "tap float x" to {
                InputEventPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"kind":"tap","x":5000.5,"y":5000,"duration_ms":50}""").jsonObject,
                )
            },
            "tap bool x" to {
                InputEventPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"kind":"tap","x":true,"y":5000,"duration_ms":50}""").jsonObject,
                )
            },
            "tap out of range" to {
                InputEventPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"kind":"tap","x":10001,"y":5000,"duration_ms":50}""").jsonObject,
                )
            },
            "swipe duration low" to {
                InputEventPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"kind":"swipe","x":0,"y":0,"end_x":100,"end_y":100,"duration_ms":19}""").jsonObject,
                )
            },
            "scroll dy out of range" to {
                InputEventPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"kind":"scroll","x":5000,"y":5000,"dx":0,"dy":-10001,"duration_ms":100}""").jsonObject,
                )
            },
            "nav_action invalid" to {
                InputEventPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"kind":"nav_action","action":"power"}""").jsonObject,
                )
            },
            "text_input both empty" to {
                InputEventPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"kind":"text_input","text":"","key":""}""").jsonObject,
                )
            },
            "text_input both set" to {
                InputEventPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"kind":"text_input","text":"hi","key":"enter"}""").jsonObject,
                )
            },
            "text_input bad key" to {
                InputEventPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"kind":"text_input","text":"","key":"escape"}""").jsonObject,
                )
            },
            "text_input too long" to {
                val longText = "x".repeat(513)
                InputEventPayload.fromJsonObject(
                    Json.parseToJsonElement("""{"kind":"text_input","text":"$longText","key":""}""").jsonObject,
                )
            },
        )

        for ((label, block) in badCases) {
            try {
                block()
                fail("Expected ProtocolException for $label")
            } catch (_: ProtocolException) {
                // Expected
            }
        }
    }
}
