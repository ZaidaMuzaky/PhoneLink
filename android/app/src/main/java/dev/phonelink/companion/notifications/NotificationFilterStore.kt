package dev.phonelink.companion.notifications

import android.content.Context
import android.content.SharedPreferences
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

const val SELF_PACKAGE = "dev.phonelink.companion"

data class NotificationFilterPolicy(
    val selfPackage: String = SELF_PACKAGE,
    val defaultAllow: Boolean = true,
    val overrides: Map<String, Boolean> = emptyMap(),
) {
    fun isAllowed(packageName: String): Boolean {
        if (packageName.isBlank() || packageName == selfPackage) {
            return false
        }
        return overrides[packageName] ?: defaultAllow
    }

    fun withUpdate(defaultAllow: Boolean, overrides: Map<String, Boolean>): NotificationFilterPolicy {
        val normalized = sortedMapOf<String, Boolean>()
        for ((pkg, allowed) in overrides) {
            if (pkg.isNotBlank() && pkg != selfPackage) {
                normalized[pkg] = allowed
            }
        }
        return copy(
            defaultAllow = defaultAllow,
            overrides = normalized.toMap(),
        )
    }

    fun withAppAllowed(packageName: String, allowed: Boolean): NotificationFilterPolicy {
        if (packageName.isBlank() || packageName == selfPackage) {
            return this
        }
        val updated = sortedMapOf<String, Boolean>()
        for ((pkg, value) in overrides) {
            if (pkg.isNotBlank() && pkg != selfPackage) {
                updated[pkg] = value
            }
        }
        if (allowed == defaultAllow) {
            updated.remove(packageName)
        } else {
            updated[packageName] = allowed
        }
        return copy(overrides = updated.toMap())
    }
}

@Serializable
private data class PersistedFilterPolicy(
    @SerialName("default_allow")
    val defaultAllow: Boolean = true,
    val overrides: Map<String, Boolean> = emptyMap(),
)

class NotificationFilterStore(context: Context) {

    private val lock = Any()
    private val appContext = context.applicationContext ?: context
    private val prefs: SharedPreferences =
        appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    private val json = Json { ignoreUnknownKeys = true }

    private val _policy = MutableStateFlow(loadPolicy())
    val policy: StateFlow<NotificationFilterPolicy> = _policy.asStateFlow()

    private val prefsListener = SharedPreferences.OnSharedPreferenceChangeListener { _, _ ->
        synchronized(lock) {
            val reloaded = loadPolicy()
            if (_policy.value != reloaded) {
                _policy.value = reloaded
            }
        }
    }

    init {
        prefs.registerOnSharedPreferenceChangeListener(prefsListener)
    }

    fun applyUpdate(defaultAllow: Boolean, overrides: Map<String, Boolean>) {
        synchronized(lock) {
            val next = _policy.value.withUpdate(defaultAllow, overrides)
            _policy.value = next
            persistPolicy(next)
        }
    }

    fun setAppAllowed(packageName: String, allowed: Boolean) {
        synchronized(lock) {
            val next = _policy.value.withAppAllowed(packageName, allowed)
            if (next != _policy.value) {
                _policy.value = next
                persistPolicy(next)
            }
        }
    }

    fun setDefaultAllow(defaultAllow: Boolean) {
        synchronized(lock) {
            val current = _policy.value
            val next = current.withUpdate(defaultAllow, current.overrides)
            if (next != current) {
                _policy.value = next
                persistPolicy(next)
            }
        }
    }

    fun isAllowed(packageName: String): Boolean = _policy.value.isAllowed(packageName)

    private fun loadPolicy(): NotificationFilterPolicy {
        val raw = prefs.getString(KEY_POLICY_JSON, null)
        if (!raw.isNullOrBlank()) {
            val parsed = runCatching {
                json.decodeFromString(PersistedFilterPolicy.serializer(), raw)
            }.getOrNull()
            if (parsed != null) {
                return NotificationFilterPolicy().withUpdate(
                    defaultAllow = parsed.defaultAllow,
                    overrides = parsed.overrides,
                )
            }
        }
        val defaultAllow = prefs.getBoolean(KEY_DEFAULT_ALLOW, true)
        val overridesRaw = prefs.getString(KEY_OVERRIDES_JSON, null)
        val overrides = if (!overridesRaw.isNullOrBlank()) {
            runCatching {
                json.decodeFromString<Map<String, Boolean>>(overridesRaw)
            }.getOrDefault(emptyMap())
        } else {
            emptyMap()
        }
        return NotificationFilterPolicy().withUpdate(
            defaultAllow = defaultAllow,
            overrides = overrides,
        )
    }

    private fun persistPolicy(policy: NotificationFilterPolicy) {
        val sortedOverrides = sortedMapOf<String, Boolean>().apply {
            for ((pkg, allowed) in policy.overrides) {
                if (pkg.isNotBlank() && pkg != policy.selfPackage) {
                    put(pkg, allowed)
                }
            }
        }
        val encodedPolicy = json.encodeToString(
            PersistedFilterPolicy(
                defaultAllow = policy.defaultAllow,
                overrides = sortedOverrides,
            ),
        )
        val encodedOverrides = json.encodeToString(sortedOverrides.toMap())
        prefs.edit()
            .putString(KEY_POLICY_JSON, encodedPolicy)
            .putBoolean(KEY_DEFAULT_ALLOW, policy.defaultAllow)
            .putString(KEY_OVERRIDES_JSON, encodedOverrides)
            .apply()
    }

    companion object {
        private const val PREFS_NAME = "phonelink_notification_filter"
        private const val KEY_POLICY_JSON = "policy_json"
        private const val KEY_DEFAULT_ALLOW = "default_allow"
        private const val KEY_OVERRIDES_JSON = "overrides"
    }
}
