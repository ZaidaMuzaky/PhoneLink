package dev.phonelink.companion.transfer

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

data class TransferRecord(
    val transferId: String,
    val direction: String,
    val purpose: String,
    val filename: String,
    val mimeType: String,
    val sizeBytes: Long,
    val bytesTransferred: Long,
    val state: String,
    val savedName: String = "",
    val error: String = "",
) {
    val isActive: Boolean
        get() = state == STATE_PENDING || state == STATE_ACTIVE

    companion object {
        const val STATE_PENDING = "pending"
        const val STATE_ACTIVE = "active"
        const val STATE_COMPLETED = "completed"
        const val STATE_FAILED = "failed"
        const val STATE_CANCELLED = "cancelled"
    }
}

object TransferBridge {
    const val MAX_FINISHED_RECORDS = 100

    private val lock = Any()
    private val _transfers = MutableStateFlow<List<TransferRecord>>(emptyList())
    val transfers: StateFlow<List<TransferRecord>> = _transfers.asStateFlow()

    fun update(record: TransferRecord) {
        synchronized(lock) {
            val current = _transfers.value
            val existingIndex = current.indexOfFirst { it.transferId == record.transferId }
            val updated = if (existingIndex >= 0) {
                val transitionedToFinished = current[existingIndex].isActive && !record.isActive
                if (transitionedToFinished) {
                    ArrayList<TransferRecord>(current.size).apply {
                        add(record)
                        for (i in current.indices) {
                            if (i != existingIndex) add(current[i])
                        }
                    }
                } else {
                    current.toMutableList().apply {
                        set(existingIndex, record)
                    }
                }
            } else {
                ArrayList<TransferRecord>(current.size + 1).apply {
                    add(record)
                    addAll(current)
                }
            }

            var finishedCount = 0
            val capped = ArrayList<TransferRecord>(updated.size)
            for (item in updated) {
                if (item.isActive) {
                    capped.add(item)
                } else if (finishedCount < MAX_FINISHED_RECORDS) {
                    capped.add(item)
                    finishedCount++
                }
            }
            _transfers.value = capped
        }
    }

    fun clearFinished() {
        synchronized(lock) {
            _transfers.value = _transfers.value.filter { it.isActive }
        }
    }

    fun clearAll() {
        synchronized(lock) {
            _transfers.value = emptyList()
        }
    }
}
