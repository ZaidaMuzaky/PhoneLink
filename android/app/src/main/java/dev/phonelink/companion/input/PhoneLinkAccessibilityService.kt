package dev.phonelink.companion.input

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.graphics.Path
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import dev.phonelink.companion.protocol.InputEventPayload

class PhoneLinkAccessibilityService : AccessibilityService() {

    private val mainHandler = Handler(Looper.getMainLooper())
    private val inputHandler: (InputEventPayload) -> Boolean = ::handleInputEvent

    override fun onServiceConnected() {
        super.onServiceConnected()
        AccessibilityInputBridge.attach(inputHandler)
        Log.i(TAG, "PhoneLinkAccessibilityService connected")
    }

    override fun onUnbind(intent: Intent?): Boolean {
        AccessibilityInputBridge.detach(inputHandler)
        Log.i(TAG, "PhoneLinkAccessibilityService unbound")
        return super.onUnbind(intent)
    }

    override fun onDestroy() {
        AccessibilityInputBridge.detach(inputHandler)
        super.onDestroy()
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        // Remote control service does not inspect or log accessibility events.
    }

    override fun onInterrupt() {
        // No continuous feedback to interrupt.
    }

    private fun handleInputEvent(event: InputEventPayload): Boolean {
        val windowManager = getSystemService(WindowManager::class.java)
        val bounds = windowManager?.currentWindowMetrics?.bounds
        val width = bounds?.width() ?: 0
        val height = bounds?.height() ?: 0

        val mapped = InputGestureMapper.mapGesture(event, width, height) ?: return false
        return mainHandler.post {
            when (mapped) {
                is MappedInputAction.Tap -> dispatchTap(mapped.x, mapped.y, mapped.durationMs)
                is MappedInputAction.Swipe -> dispatchSwipe(
                    mapped.x1,
                    mapped.y1,
                    mapped.x2,
                    mapped.y2,
                    mapped.durationMs,
                )
                is MappedInputAction.GlobalNav -> executeGlobalNav(mapped.action)
                is MappedInputAction.TextInput -> executeTextInput(mapped.text, mapped.key)
            }
        }
    }

    private fun dispatchTap(x: Float, y: Float, durationMs: Long) {
        val path = Path().apply { moveTo(x, y) }
        val stroke = GestureDescription.StrokeDescription(path, 0L, durationMs)
        val gesture = GestureDescription.Builder().addStroke(stroke).build()
        dispatchGesture(gesture, null, null)
    }

    private fun dispatchSwipe(x1: Float, y1: Float, x2: Float, y2: Float, durationMs: Long) {
        val path = Path().apply {
            moveTo(x1, y1)
            lineTo(x2, y2)
        }
        val stroke = GestureDescription.StrokeDescription(path, 0L, durationMs)
        val gesture = GestureDescription.Builder().addStroke(stroke).build()
        dispatchGesture(gesture, null, null)
    }

    private fun executeGlobalNav(action: String) {
        val globalAction = when (action) {
            "back" -> GLOBAL_ACTION_BACK
            "home" -> GLOBAL_ACTION_HOME
            "recents" -> GLOBAL_ACTION_RECENTS
            else -> return
        }
        performGlobalAction(globalAction)
    }

    private fun executeTextInput(text: String, key: String) {
        val root = rootInActiveWindow ?: return
        val focused = root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
        try {
            if (focused == null) return
            if (key == "enter") {
                val imeEnterId = AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id
                if (supportsAction(focused, imeEnterId)) {
                    focused.performAction(imeEnterId)
                } else if (supportsAction(focused, AccessibilityNodeInfo.ACTION_SET_TEXT)) {
                    val existing = existingEditableText(focused)
                    setNodeText(focused, existing + "\n")
                }
                return
            }

            if (supportsAction(focused, AccessibilityNodeInfo.ACTION_SET_TEXT)) {
                val existing = existingEditableText(focused)
                val updated = InputGestureMapper.applyTextEdit(existing, text, key) ?: return
                setNodeText(focused, updated)
            } else if (text.isNotEmpty()) {
                val clipboard = getSystemService(ClipboardManager::class.java) ?: return
                clipboard.setPrimaryClip(ClipData.newPlainText("phonelink_input", text))
                focused.performAction(AccessibilityNodeInfo.ACTION_PASTE)
            }
        } finally {
            recycleCompat(focused)
            recycleCompat(root)
        }
    }

    private fun existingEditableText(node: AccessibilityNodeInfo): String =
        if (node.isShowingHintText) "" else node.text?.toString().orEmpty()

    private fun setNodeText(node: AccessibilityNodeInfo, text: String) {
        val args = Bundle().apply {
            putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text)
        }
        node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
    }

    private fun supportsAction(node: AccessibilityNodeInfo, actionId: Int): Boolean =
        node.actionList.any { it.id == actionId }

    private fun recycleCompat(node: AccessibilityNodeInfo?) {
        if (node != null && Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            @Suppress("DEPRECATION")
            node.recycle()
        }
    }

    companion object {
        private const val TAG = "PhoneLinkA11y"
    }
}
