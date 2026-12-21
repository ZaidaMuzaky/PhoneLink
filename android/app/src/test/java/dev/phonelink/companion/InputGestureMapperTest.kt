package dev.phonelink.companion

import dev.phonelink.companion.input.AccessibilityInputBridge
import dev.phonelink.companion.input.InputGestureMapper
import dev.phonelink.companion.input.MappedInputAction
import dev.phonelink.companion.protocol.InputEventPayload
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class InputGestureMapperTest {

    private var activeHandler: ((InputEventPayload) -> Boolean)? = null

    @After
    fun tearDown() {
        activeHandler?.let { AccessibilityInputBridge.detach(it) }
        activeHandler = null
    }

    @Test
    fun normToPixel_mapsAndClampsCorrectly() {
        assertEquals(0f, InputGestureMapper.normToPixel(0, 1080), 0.001f)
        assertEquals(1079f, InputGestureMapper.normToPixel(10_000, 1080), 0.001f)
        assertEquals(539.5f, InputGestureMapper.normToPixel(5_000, 1080), 0.001f)
        assertEquals(0f, InputGestureMapper.normToPixel(-500, 1080), 0.001f)
        assertEquals(1079f, InputGestureMapper.normToPixel(15_000, 1080), 0.001f)
        assertEquals(0f, InputGestureMapper.normToPixel(5_000, 0), 0.001f)
        assertEquals(0f, InputGestureMapper.normToPixel(5_000, -100), 0.001f)
    }

    @Test
    fun mapGesture_tap_mapsCoordsAndClampsDuration() {
        val event = InputEventPayload(kind = "tap", x = 5_000, y = 2_500, durationMs = 50)
        val action = InputGestureMapper.mapGesture(event, 1080, 2400) as MappedInputAction.Tap
        assertEquals(539.5f, action.x, 0.01f)
        assertEquals(599.75f, action.y, 0.01f)
        assertEquals(50L, action.durationMs)

        val tooShort = InputEventPayload(kind = "tap", x = 0, y = 0, durationMs = 1)
        assertEquals(10L, (InputGestureMapper.mapGesture(tooShort, 1080, 2400) as MappedInputAction.Tap).durationMs)

        val tooLong = InputEventPayload(kind = "tap", x = 0, y = 0, durationMs = 9999)
        assertEquals(2000L, (InputGestureMapper.mapGesture(tooLong, 1080, 2400) as MappedInputAction.Tap).durationMs)

        assertNull(InputGestureMapper.mapGesture(event, 0, 2400))
        assertNull(InputGestureMapper.mapGesture(event, 1080, 0))
    }

    @Test
    fun mapGesture_swipe_mapsEndpointsAndClampsDuration() {
        val event = InputEventPayload(
            kind = "swipe",
            x = 0,
            y = 10_000,
            endX = 10_000,
            endY = 0,
            durationMs = 250,
        )
        val action = InputGestureMapper.mapGesture(event, 1001, 2001) as MappedInputAction.Swipe
        assertEquals(0f, action.x1, 0.01f)
        assertEquals(2000f, action.y1, 0.01f)
        assertEquals(1000f, action.x2, 0.01f)
        assertEquals(0f, action.y2, 0.01f)
        assertEquals(250L, action.durationMs)

        val tooShort = event.copy(durationMs = 5)
        assertEquals(20L, (InputGestureMapper.mapGesture(tooShort, 1001, 2001) as MappedInputAction.Swipe).durationMs)

        val tooLong = event.copy(durationMs = 5000)
        assertEquals(2000L, (InputGestureMapper.mapGesture(tooLong, 1001, 2001) as MappedInputAction.Swipe).durationMs)

        assertNull(InputGestureMapper.mapGesture(event, -1, 2001))
    }

    @Test
    fun mapGesture_scroll_appliesDeltaAndClampsEndpoints() {
        val scrollDown = InputEventPayload(
            kind = "scroll",
            x = 5_000,
            y = 5_000,
            dx = 0,
            dy = -1_500,
            durationMs = 150,
        )
        val action = InputGestureMapper.mapGesture(scrollDown, 1001, 2001) as MappedInputAction.Swipe
        assertEquals(500f, action.x1, 0.01f)
        assertEquals(1000f, action.y1, 0.01f)
        assertEquals(500f, action.x2, 0.01f)
        assertEquals(700f, action.y2, 0.01f)
        assertEquals(150L, action.durationMs)

        val clampLow = InputEventPayload(kind = "scroll", x = 500, y = 500, dx = -2000, dy = -2000, durationMs = 10)
        val clampedLow = InputGestureMapper.mapGesture(clampLow, 1001, 2001) as MappedInputAction.Swipe
        assertEquals(0f, clampedLow.x2, 0.01f)
        assertEquals(0f, clampedLow.y2, 0.01f)
        assertEquals(20L, clampedLow.durationMs)

        val clampHigh = InputEventPayload(kind = "scroll", x = 9500, y = 9500, dx = 2000, dy = 2000, durationMs = 5000)
        val clampedHigh = InputGestureMapper.mapGesture(clampHigh, 1001, 2001) as MappedInputAction.Swipe
        assertEquals(1000f, clampedHigh.x2, 0.01f)
        assertEquals(2000f, clampedHigh.y2, 0.01f)
        assertEquals(2000L, clampedHigh.durationMs)

        assertNull(InputGestureMapper.mapGesture(scrollDown, 0, 2001))
    }

    @Test
    fun mapGesture_navAction_validatesActionSet() {
        for (nav in listOf("back", "home", "recents")) {
            val event = InputEventPayload(kind = "nav_action", action = nav)
            assertEquals(MappedInputAction.GlobalNav(nav), InputGestureMapper.mapGesture(event, 0, 0))
        }
        assertNull(InputGestureMapper.mapGesture(InputEventPayload(kind = "nav_action", action = "power"), 1080, 2400))
    }

    @Test
    fun mapGesture_textInputAndUnknownKind() {
        val textEvt = InputEventPayload(kind = "text_input", text = "Hello 你好", key = "")
        assertEquals(MappedInputAction.TextInput("Hello 你好", ""), InputGestureMapper.mapGesture(textEvt, 0, 0))

        val keyEvt = InputEventPayload(kind = "text_input", text = "", key = "backspace")
        assertEquals(MappedInputAction.TextInput("", "backspace"), InputGestureMapper.mapGesture(keyEvt, 0, 0))

        val emptyEvt = InputEventPayload(kind = "text_input", text = "", key = "")
        assertNull(InputGestureMapper.mapGesture(emptyEvt, 1080, 2400))

        val invalidKeyEvt = InputEventPayload(kind = "text_input", text = "", key = "escape")
        assertNull(InputGestureMapper.mapGesture(invalidKeyEvt, 1080, 2400))

        val unknownKind = InputEventPayload(kind = "pinch")
        assertNull(InputGestureMapper.mapGesture(unknownKind, 1080, 2400))
    }

    @Test
    fun applyTextEdit_handlesAppendTabEnterAndCodePointSafeBackspace() {
        assertEquals("abcde", InputGestureMapper.applyTextEdit("abc", "de", ""))
        assertEquals("Hello 你好", InputGestureMapper.applyTextEdit("Hello ", "你好", ""))
        assertEquals("abc\t", InputGestureMapper.applyTextEdit("abc", "", "tab"))
        assertNull(InputGestureMapper.applyTextEdit("abc", "", "enter"))
        assertNull(InputGestureMapper.applyTextEdit("abc", "", ""))
        assertNull(InputGestureMapper.applyTextEdit("abc", "", "unknown"))

        assertEquals("", InputGestureMapper.applyTextEdit("", "", "backspace"))
        assertEquals("ab", InputGestureMapper.applyTextEdit("abc", "", "backspace"))
        // Surrogate pair emoji (U+1F600) must be removed atomically
        assertEquals("Hi ", InputGestureMapper.applyTextEdit("Hi 😀", "", "backspace"))
        assertEquals("", InputGestureMapper.applyTextEdit("😀", "", "backspace"))
        assertEquals("A😀", InputGestureMapper.applyTextEdit("A😀B", "", "backspace"))
    }

    @Test
    fun accessibilityInputBridge_attachDetachIdentityGuard() {
        val sample = InputEventPayload(kind = "nav_action", action = "back")
        assertFalse(AccessibilityInputBridge.isEnabled.value)
        assertFalse(AccessibilityInputBridge.dispatch(sample))

        val received1 = mutableListOf<InputEventPayload>()
        val handler1: (InputEventPayload) -> Boolean = {
            received1.add(it)
            true
        }
        val handler2: (InputEventPayload) -> Boolean = { false }

        AccessibilityInputBridge.attach(handler1)
        activeHandler = handler1
        assertTrue(AccessibilityInputBridge.isEnabled.value)
        assertTrue(AccessibilityInputBridge.dispatch(sample))
        assertEquals(listOf(sample), received1)

        // Detaching a different handler must NOT disable or clear handler1
        AccessibilityInputBridge.detach(handler2)
        assertTrue(AccessibilityInputBridge.isEnabled.value)
        assertTrue(AccessibilityInputBridge.dispatch(sample))

        // Replacing with handler2 and detaching handler1 must keep handler2 active
        AccessibilityInputBridge.attach(handler2)
        activeHandler = handler2
        AccessibilityInputBridge.detach(handler1)
        assertTrue(AccessibilityInputBridge.isEnabled.value)
        assertFalse(AccessibilityInputBridge.dispatch(sample))

        // Detaching active handler2 disables the bridge
        AccessibilityInputBridge.detach(handler2)
        activeHandler = null
        assertFalse(AccessibilityInputBridge.isEnabled.value)
    }
}
