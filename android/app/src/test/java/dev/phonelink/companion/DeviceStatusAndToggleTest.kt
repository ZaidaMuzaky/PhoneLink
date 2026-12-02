package dev.phonelink.companion

import android.app.NotificationManager
import android.media.AudioManager
import android.os.BatteryManager
import dev.phonelink.companion.device.DeviceStatusMapper
import dev.phonelink.companion.device.QuickToggleController
import dev.phonelink.companion.device.SystemToggleAdapter
import dev.phonelink.companion.protocol.QuickTogglePayload
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DeviceStatusAndToggleTest {

    private class FakeSystemToggleAdapter(
        var currentDndAccess: Boolean = false,
        var currentDnd: Boolean = false,
        var currentRinger: String = "normal",
        var throwOnSetDnd: Throwable? = null,
        var throwOnSetRinger: Throwable? = null,
    ) : SystemToggleAdapter {
        var setDndCalls = 0
        var setRingerCalls = 0

        override fun hasDndAccess(): Boolean = currentDndAccess

        override fun isDndEnabled(): Boolean = currentDnd

        override fun getRingerMode(): String = currentRinger

        override fun setDndEnabled(enabled: Boolean) {
            setDndCalls += 1
            throwOnSetDnd?.let { throw it }
            currentDnd = enabled
        }

        override fun setRingerMode(mode: String) {
            setRingerCalls += 1
            throwOnSetRinger?.let { throw it }
            currentRinger = mode
        }
    }

    @Test
    fun computeBatteryPctHandlesInvalidAndValidBounds() {
        assertEquals(-1, DeviceStatusMapper.computeBatteryPct(-1, 100))
        assertEquals(-1, DeviceStatusMapper.computeBatteryPct(50, 0))
        assertEquals(-1, DeviceStatusMapper.computeBatteryPct(50, -10))
        assertEquals(0, DeviceStatusMapper.computeBatteryPct(0, 100))
        assertEquals(85, DeviceStatusMapper.computeBatteryPct(85, 100))
        assertEquals(50, DeviceStatusMapper.computeBatteryPct(1, 2))
        assertEquals(100, DeviceStatusMapper.computeBatteryPct(150, 100))
    }

    @Test
    fun isChargingStatusDetectsChargingAndFull() {
        assertTrue(DeviceStatusMapper.isChargingStatus(BatteryManager.BATTERY_STATUS_CHARGING))
        assertTrue(DeviceStatusMapper.isChargingStatus(BatteryManager.BATTERY_STATUS_FULL))
        assertFalse(DeviceStatusMapper.isChargingStatus(BatteryManager.BATTERY_STATUS_DISCHARGING))
        assertFalse(DeviceStatusMapper.isChargingStatus(BatteryManager.BATTERY_STATUS_NOT_CHARGING))
        assertFalse(DeviceStatusMapper.isChargingStatus(BatteryManager.BATTERY_STATUS_UNKNOWN))
    }

    @Test
    fun rssiToSignalBarsMapsAllBuckets() {
        assertEquals(0, DeviceStatusMapper.rssiToSignalBars(Int.MIN_VALUE))
        assertEquals(0, DeviceStatusMapper.rssiToSignalBars(-127))
        assertEquals(0, DeviceStatusMapper.rssiToSignalBars(-100))
        assertEquals(1, DeviceStatusMapper.rssiToSignalBars(-99))
        assertEquals(1, DeviceStatusMapper.rssiToSignalBars(-80))
        assertEquals(2, DeviceStatusMapper.rssiToSignalBars(-79))
        assertEquals(2, DeviceStatusMapper.rssiToSignalBars(-70))
        assertEquals(3, DeviceStatusMapper.rssiToSignalBars(-69))
        assertEquals(3, DeviceStatusMapper.rssiToSignalBars(-60))
        assertEquals(4, DeviceStatusMapper.rssiToSignalBars(-59))
        assertEquals(4, DeviceStatusMapper.rssiToSignalBars(-35))
    }

    @Test
    fun sanitizeSsidStripsQuotesAndRejectsUnknownSentinels() {
        assertEquals("", DeviceStatusMapper.sanitizeSsid(null))
        assertEquals("", DeviceStatusMapper.sanitizeSsid(""))
        assertEquals("", DeviceStatusMapper.sanitizeSsid("   "))
        assertEquals("", DeviceStatusMapper.sanitizeSsid("\"\""))
        assertEquals("", DeviceStatusMapper.sanitizeSsid("<unknown ssid>"))
        assertEquals("", DeviceStatusMapper.sanitizeSsid("\"<unknown ssid>\""))
        assertEquals("", DeviceStatusMapper.sanitizeSsid("0x"))
        assertEquals("", DeviceStatusMapper.sanitizeSsid("\"0x\""))
        assertEquals("Home · 5GHz", DeviceStatusMapper.sanitizeSsid("\"Home · 5GHz\""))
        assertEquals("CafeWifi", DeviceStatusMapper.sanitizeSsid("  \"CafeWifi\"  "))
        assertEquals("DirectSsid", DeviceStatusMapper.sanitizeSsid("DirectSsid"))
    }

    @Test
    fun ringerModeAndDndFilterMapping() {
        assertEquals("vibrate", DeviceStatusMapper.ringerModeToWire(AudioManager.RINGER_MODE_VIBRATE))
        assertEquals("silent", DeviceStatusMapper.ringerModeToWire(AudioManager.RINGER_MODE_SILENT))
        assertEquals("normal", DeviceStatusMapper.ringerModeToWire(AudioManager.RINGER_MODE_NORMAL))
        assertEquals("normal", DeviceStatusMapper.ringerModeToWire(99))

        assertFalse(DeviceStatusMapper.isDndEnabled(NotificationManager.INTERRUPTION_FILTER_ALL))
        assertFalse(DeviceStatusMapper.isDndEnabled(NotificationManager.INTERRUPTION_FILTER_UNKNOWN))
        assertTrue(DeviceStatusMapper.isDndEnabled(NotificationManager.INTERRUPTION_FILTER_PRIORITY))
        assertTrue(DeviceStatusMapper.isDndEnabled(NotificationManager.INTERRUPTION_FILTER_NONE))
        assertTrue(DeviceStatusMapper.isDndEnabled(NotificationManager.INTERRUPTION_FILTER_ALARMS))
    }

    @Test
    fun quickToggleDndRequiresDndAccessAndReturnsActualState() {
        val deniedAdapter = FakeSystemToggleAdapter(
            currentDndAccess = false,
            currentDnd = false,
            currentRinger = "normal",
        )
        val deniedController = QuickToggleController(deniedAdapter)

        val deniedResult = deniedController.handle(QuickTogglePayload(target = "dnd", value = "on"))
        assertEquals("dnd", deniedResult.target)
        assertFalse(deniedResult.applied)
        assertEquals("missing_dnd_access", deniedResult.reason)
        assertFalse(deniedResult.dndEnabled)
        assertFalse(deniedResult.dndAccess)
        assertEquals(0, deniedAdapter.setDndCalls)

        val grantedAdapter = FakeSystemToggleAdapter(
            currentDndAccess = true,
            currentDnd = false,
            currentRinger = "vibrate",
        )
        val grantedController = QuickToggleController(grantedAdapter)

        val onResult = grantedController.handle(QuickTogglePayload(target = "dnd", value = "on"))
        assertTrue(onResult.applied)
        assertEquals("ok", onResult.reason)
        assertTrue(onResult.dndEnabled)
        assertEquals("vibrate", onResult.ringerMode)
        assertTrue(onResult.dndAccess)

        val offResult = grantedController.handle(QuickTogglePayload(target = "dnd", value = "off"))
        assertTrue(offResult.applied)
        assertEquals("ok", offResult.reason)
        assertFalse(offResult.dndEnabled)
    }

    @Test
    fun quickToggleRingerAllowsNormalAndVibrateWithoutDndAccess() {
        val adapter = FakeSystemToggleAdapter(
            currentDndAccess = false,
            currentDnd = false,
            currentRinger = "normal",
        )
        val controller = QuickToggleController(adapter)

        val toVibrate = controller.handle(QuickTogglePayload(target = "ringer", value = "vibrate"))
        assertTrue(toVibrate.applied)
        assertEquals("ok", toVibrate.reason)
        assertEquals("vibrate", toVibrate.ringerMode)
        assertFalse(toVibrate.dndAccess)

        val toNormal = controller.handle(QuickTogglePayload(target = "ringer", value = "normal"))
        assertTrue(toNormal.applied)
        assertEquals("ok", toNormal.reason)
        assertEquals("normal", toNormal.ringerMode)
    }

    @Test
    fun quickToggleRingerSilentInAndOutRequiresDndAccess() {
        val enteringDenied = FakeSystemToggleAdapter(
            currentDndAccess = false,
            currentRinger = "normal",
        )
        val enterRes = QuickToggleController(enteringDenied).handle(
            QuickTogglePayload(target = "ringer", value = "silent"),
        )
        assertFalse(enterRes.applied)
        assertEquals("missing_dnd_access", enterRes.reason)
        assertEquals("normal", enterRes.ringerMode)
        assertEquals(0, enteringDenied.setRingerCalls)

        val leavingDenied = FakeSystemToggleAdapter(
            currentDndAccess = false,
            currentRinger = "silent",
        )
        val leaveRes = QuickToggleController(leavingDenied).handle(
            QuickTogglePayload(target = "ringer", value = "normal"),
        )
        assertFalse(leaveRes.applied)
        assertEquals("missing_dnd_access", leaveRes.reason)
        assertEquals("silent", leaveRes.ringerMode)
        assertEquals(0, leavingDenied.setRingerCalls)

        val granted = FakeSystemToggleAdapter(
            currentDndAccess = true,
            currentRinger = "normal",
        )
        val controller = QuickToggleController(granted)
        val silentRes = controller.handle(QuickTogglePayload(target = "ringer", value = "silent"))
        assertTrue(silentRes.applied)
        assertEquals("silent", silentRes.ringerMode)

        val backToVibrate = controller.handle(QuickTogglePayload(target = "ringer", value = "vibrate"))
        assertTrue(backToVibrate.applied)
        assertEquals("vibrate", backToVibrate.ringerMode)
    }

    @Test
    fun quickToggleCatchesExceptionsAndRejectsUnsupportedTargetsOrValues() {
        val securityAdapter = FakeSystemToggleAdapter(
            currentDndAccess = true,
            throwOnSetDnd = SecurityException("Policy access revoked"),
            throwOnSetRinger = SecurityException("Ringer policy denied"),
        )
        val secController = QuickToggleController(securityAdapter)
        val secDnd = secController.handle(QuickTogglePayload(target = "dnd", value = "on"))
        assertFalse(secDnd.applied)
        assertEquals("missing_dnd_access", secDnd.reason)

        val secRinger = secController.handle(QuickTogglePayload(target = "ringer", value = "silent"))
        assertFalse(secRinger.applied)
        assertEquals("missing_dnd_access", secRinger.reason)

        val errorAdapter = FakeSystemToggleAdapter(
            currentDndAccess = true,
            throwOnSetDnd = IllegalStateException("Audio service dead"),
            throwOnSetRinger = IllegalStateException("Service unavailable"),
        )
        val errController = QuickToggleController(errorAdapter)
        val errDnd = errController.handle(QuickTogglePayload(target = "dnd", value = "on"))
        assertFalse(errDnd.applied)
        assertEquals("error", errDnd.reason)

        val errRinger = errController.handle(QuickTogglePayload(target = "ringer", value = "vibrate"))
        assertFalse(errRinger.applied)
        assertEquals("error", errRinger.reason)

        val badTarget = errController.handle(QuickTogglePayload(target = "bluetooth", value = "on"))
        assertFalse(badTarget.applied)
        assertEquals("unsupported", badTarget.reason)

        val badDndVal = errController.handle(QuickTogglePayload(target = "dnd", value = "toggle"))
        assertFalse(badDndVal.applied)
        assertEquals("unsupported", badDndVal.reason)

        val badRingerVal = errController.handle(QuickTogglePayload(target = "ringer", value = "loud"))
        assertFalse(badRingerVal.applied)
        assertEquals("unsupported", badRingerVal.reason)
    }
}
