package dev.phonelink.companion.photos

import android.content.ContentResolver
import android.content.ContentUris
import android.content.Context
import android.database.ContentObserver
import android.graphics.Bitmap
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.util.Size
import dev.phonelink.companion.protocol.Phase2Plan1Limits
import dev.phonelink.companion.protocol.Phase2Plan3Limits
import dev.phonelink.companion.protocol.PhotoItemPayload
import dev.phonelink.companion.protocol.PhotoThumbnailResponsePayload
import dev.phonelink.companion.protocol.PhotosListResponsePayload
import dev.phonelink.companion.protocol.ProtocolException
import dev.phonelink.companion.transfer.TransferSource
import dev.phonelink.companion.ui.PermissionChecker
import dev.phonelink.companion.ui.PhotoPermissionState
import java.io.ByteArrayOutputStream
import java.io.FileNotFoundException
import java.io.InputStream
import java.util.Base64

private val THUMB_SCALE_STEPS = intArrayOf(100, 75, 50, 35, 25)
private val THUMB_QUALITY_STEPS = intArrayOf(85, 70, 55, 40, 30)

internal data class PhotoRow(
    val id: Long,
    val dateAddedSec: Long,
    val item: PhotoItemPayload,
)

sealed class PhotoSourceResult {
    data class Ready(val source: TransferSource) : PhotoSourceResult()
    data object NotFound : PhotoSourceResult()
    data object PermissionDenied : PhotoSourceResult()
    data object TooLarge : PhotoSourceResult()
}

fun compressToThumbnailBudget(
    maxBytes: Int = Phase2Plan3Limits.THUMB_MAX_BYTES,
    encodeAttempt: (quality: Int, scalePercent: Int) -> ByteArray?,
): ByteArray? {
    for (scalePercent in THUMB_SCALE_STEPS) {
        for (quality in THUMB_QUALITY_STEPS) {
            val bytes = encodeAttempt(quality, scalePercent) ?: continue
            if (bytes.isNotEmpty() && bytes.size <= maxBytes) {
                return bytes
            }
        }
    }
    return null
}

internal fun parsePhotoId(raw: String): Long? {
    if (raw.isEmpty() || !raw.all { it in '0'..'9' }) return null
    return raw.toLongOrNull()?.takeIf { it >= 0L }
}

internal fun buildMediaStoreSelection(cursor: ParsedCursor?): Pair<String, Array<String>> {
    val base = "(${MediaStore.Images.Media.IS_PENDING} = 0 AND ${MediaStore.Images.Media.IS_TRASHED} = 0)"
    if (cursor == null) {
        return base to emptyArray()
    }
    val dateArg = cursor.dateAddedSec.toString()
    val idArg = cursor.id.toString()
    val selection = "$base AND ((${MediaStore.Images.Media.DATE_ADDED} < ?) OR " +
        "(${MediaStore.Images.Media.DATE_ADDED} = ? AND ${MediaStore.Images.Media._ID} < ?))"
    return selection to arrayOf(dateArg, dateArg, idArg)
}

internal fun paginatePhotoRows(
    rows: List<PhotoRow>,
    limit: Int,
    partialAccess: Boolean,
): PhotosListResponsePayload {
    val clampedLimit = limit.coerceIn(Phase2Plan3Limits.LIST_LIMIT_MIN, Phase2Plan3Limits.LIST_LIMIT_MAX)
    val hasMore = rows.size > clampedLimit
    val pageRows = if (hasMore) rows.subList(0, clampedLimit) else rows
    val nextCursor = if (hasMore && pageRows.isNotEmpty()) {
        val last = pageRows.last()
        PhotoCursor.format(last.dateAddedSec, last.id)
    } else {
        ""
    }
    return PhotosListResponsePayload(
        permissionGranted = true,
        partialAccess = partialAccess,
        photos = pageRows.map { it.item },
        nextCursor = nextCursor,
        hasMore = hasMore,
    )
}

class PhotoRepository(
    private val context: Context,
    private val permissionChecker: () -> PhotoPermissionState = {
        PermissionChecker.checkPhotoPermission(context)
    },
) {
    private val observerLock = Any()
    private val mainHandler by lazy { Handler(Looper.getMainLooper()) }
    private var contentObserver: ContentObserver? = null
    private var debounceRunnable: Runnable? = null

    fun listPhotos(limit: Int, cursor: String): PhotosListResponsePayload {
        val permission = permissionChecker()
        if (permission == PhotoPermissionState.DENIED) {
            return PhotosListResponsePayload(
                permissionGranted = false,
                partialAccess = false,
                photos = emptyList(),
                nextCursor = "",
                hasMore = false,
            )
        }

        val parsedCursor = if (cursor.isEmpty()) {
            null
        } else {
            PhotoCursor.parse(cursor) ?: throw ProtocolException("Invalid cursor '$cursor'")
        }

        val clampedLimit = limit.coerceIn(Phase2Plan3Limits.LIST_LIMIT_MIN, Phase2Plan3Limits.LIST_LIMIT_MAX)
        val (selection, selectionArgs) = buildMediaStoreSelection(parsedCursor)
        val queryArgs = Bundle().apply {
            putString(ContentResolver.QUERY_ARG_SQL_SELECTION, selection)
            putStringArray(ContentResolver.QUERY_ARG_SQL_SELECTION_ARGS, selectionArgs)
            putString(
                ContentResolver.QUERY_ARG_SQL_SORT_ORDER,
                "${MediaStore.Images.Media.DATE_ADDED} DESC, ${MediaStore.Images.Media._ID} DESC",
            )
            putInt(ContentResolver.QUERY_ARG_LIMIT, clampedLimit + 1)
        }
        val projection = arrayOf(
            MediaStore.Images.Media._ID,
            MediaStore.Images.Media.DISPLAY_NAME,
            MediaStore.Images.Media.MIME_TYPE,
            MediaStore.Images.Media.SIZE,
            MediaStore.Images.Media.WIDTH,
            MediaStore.Images.Media.HEIGHT,
            MediaStore.Images.Media.DATE_ADDED,
            MediaStore.Images.Media.DATE_TAKEN,
        )

        val rows = ArrayList<PhotoRow>(clampedLimit + 1)
        try {
            context.contentResolver.query(
                MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
                projection,
                queryArgs,
                null,
            )?.use { c ->
                val idIdx = c.getColumnIndexOrThrow(MediaStore.Images.Media._ID)
                val nameIdx = c.getColumnIndex(MediaStore.Images.Media.DISPLAY_NAME)
                val mimeIdx = c.getColumnIndex(MediaStore.Images.Media.MIME_TYPE)
                val sizeIdx = c.getColumnIndex(MediaStore.Images.Media.SIZE)
                val widthIdx = c.getColumnIndex(MediaStore.Images.Media.WIDTH)
                val heightIdx = c.getColumnIndex(MediaStore.Images.Media.HEIGHT)
                val dateAddedIdx = c.getColumnIndex(MediaStore.Images.Media.DATE_ADDED)
                val dateTakenIdx = c.getColumnIndex(MediaStore.Images.Media.DATE_TAKEN)

                while (c.moveToNext() && rows.size < clampedLimit + 1) {
                    val id = c.getLong(idIdx)
                    if (id < 0L) continue
                    val rawName = if (nameIdx >= 0 && !c.isNull(nameIdx)) c.getString(nameIdx) else null
                    val rawMime = if (mimeIdx >= 0 && !c.isNull(mimeIdx)) c.getString(mimeIdx) else null
                    val size = if (sizeIdx >= 0 && !c.isNull(sizeIdx)) c.getLong(sizeIdx) else 0L
                    val width = if (widthIdx >= 0 && !c.isNull(widthIdx)) c.getInt(widthIdx) else 0
                    val height = if (heightIdx >= 0 && !c.isNull(heightIdx)) c.getInt(heightIdx) else 0
                    val dateAddedSec = if (dateAddedIdx >= 0 && !c.isNull(dateAddedIdx)) {
                        c.getLong(dateAddedIdx).coerceAtLeast(0L)
                    } else {
                        0L
                    }
                    val dateTaken = if (dateTakenIdx >= 0 && !c.isNull(dateTakenIdx)) {
                        c.getLong(dateTakenIdx)
                    } else {
                        0L
                    }
                    val dateTakenMs = if (dateTaken > 0L) dateTaken else dateAddedSec * 1000L

                    rows.add(
                        PhotoRow(
                            id = id,
                            dateAddedSec = dateAddedSec,
                            item = PhotoItemPayload(
                                photoId = id.toString(),
                                filename = rawName?.takeIf { it.isNotBlank() } ?: "photo_$id.jpg",
                                mimeType = rawMime?.takeIf { it.isNotBlank() } ?: DEFAULT_MIME_TYPE,
                                sizeBytes = size.coerceAtLeast(0L),
                                width = width.coerceAtLeast(0),
                                height = height.coerceAtLeast(0),
                                dateTakenMs = dateTakenMs.coerceAtLeast(0L),
                            ),
                        ),
                    )
                }
            }
        } catch (_: SecurityException) {
            return PhotosListResponsePayload(
                permissionGranted = false,
                partialAccess = false,
                photos = emptyList(),
                nextCursor = "",
                hasMore = false,
            )
        }

        return paginatePhotoRows(
            rows = rows,
            limit = clampedLimit,
            partialAccess = permission == PhotoPermissionState.GRANTED_SELECTED,
        )
    }

    fun loadThumbnail(photoId: String, maxDim: Int): PhotoThumbnailResponsePayload {
        if (permissionChecker() == PhotoPermissionState.DENIED) {
            return errorThumbnail(photoId, "permission_denied")
        }
        val numericId = parsePhotoId(photoId) ?: return errorThumbnail(photoId, "not_found")
        val dim = maxDim.coerceIn(Phase2Plan3Limits.THUMB_DIM_MIN, Phase2Plan3Limits.THUMB_DIM_MAX)
        val uri = ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, numericId)

        val sourceBitmap = try {
            context.contentResolver.loadThumbnail(uri, Size(dim, dim), null)
        } catch (_: FileNotFoundException) {
            return errorThumbnail(photoId, "not_found")
        } catch (_: SecurityException) {
            return errorThumbnail(photoId, "permission_denied")
        } catch (_: Exception) {
            return errorThumbnail(photoId, "decode_error")
        }

        var encodedWidth = 0
        var encodedHeight = 0
        val jpegBytes = try {
            var result: ByteArray? = null
            outer@ for (scalePercent in THUMB_SCALE_STEPS) {
                val candidate = if (scalePercent >= 100) {
                    sourceBitmap
                } else {
                    val targetW = ((sourceBitmap.width * scalePercent) / 100).coerceAtLeast(1)
                    val targetH = ((sourceBitmap.height * scalePercent) / 100).coerceAtLeast(1)
                    Bitmap.createScaledBitmap(sourceBitmap, targetW, targetH, true)
                }
                try {
                    for (quality in THUMB_QUALITY_STEPS) {
                        val out = ByteArrayOutputStream()
                        if (!candidate.compress(Bitmap.CompressFormat.JPEG, quality, out)) {
                            continue
                        }
                        val bytes = out.toByteArray()
                        if (bytes.isNotEmpty() && bytes.size <= Phase2Plan3Limits.THUMB_MAX_BYTES) {
                            encodedWidth = candidate.width
                            encodedHeight = candidate.height
                            result = bytes
                            break@outer
                        }
                    }
                } finally {
                    if (candidate !== sourceBitmap) {
                        candidate.recycle()
                    }
                }
            }
            result
        } catch (_: Exception) {
            null
        } finally {
            sourceBitmap.recycle()
        }

        if (jpegBytes == null) {
            return errorThumbnail(photoId, "decode_error")
        }

        return PhotoThumbnailResponsePayload(
            photoId = photoId,
            mimeType = THUMB_MIME_TYPE,
            width = encodedWidth,
            height = encodedHeight,
            dataB64 = Base64.getEncoder().encodeToString(jpegBytes),
            error = "",
        )
    }

    fun openPhotoSource(photoId: String): PhotoSourceResult {
        if (permissionChecker() == PhotoPermissionState.DENIED) {
            return PhotoSourceResult.PermissionDenied
        }
        val numericId = parsePhotoId(photoId) ?: return PhotoSourceResult.NotFound
        val uri = ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, numericId)
        val projection = arrayOf(
            MediaStore.Images.Media.DISPLAY_NAME,
            MediaStore.Images.Media.MIME_TYPE,
            MediaStore.Images.Media.SIZE,
        )

        val metadata = try {
            context.contentResolver.query(uri, projection, null, null, null)?.use { c ->
                if (!c.moveToFirst()) return@use null
                val nameIdx = c.getColumnIndex(MediaStore.Images.Media.DISPLAY_NAME)
                val mimeIdx = c.getColumnIndex(MediaStore.Images.Media.MIME_TYPE)
                val sizeIdx = c.getColumnIndex(MediaStore.Images.Media.SIZE)
                val name = if (nameIdx >= 0 && !c.isNull(nameIdx)) c.getString(nameIdx) else null
                val mime = if (mimeIdx >= 0 && !c.isNull(mimeIdx)) c.getString(mimeIdx) else null
                val size = if (sizeIdx >= 0 && !c.isNull(sizeIdx)) c.getLong(sizeIdx) else -1L
                Triple(name, mime, size)
            }
        } catch (_: SecurityException) {
            return PhotoSourceResult.PermissionDenied
        } catch (_: FileNotFoundException) {
            return PhotoSourceResult.NotFound
        } catch (_: Exception) {
            return PhotoSourceResult.NotFound
        } ?: return PhotoSourceResult.NotFound

        val (rawName, rawMime, rawSize) = metadata
        val maxBytes = Phase2Plan1Limits.MAX_BYTES_BY_PURPOSE.getValue("photo")
        if (rawSize < 0L) {
            return PhotoSourceResult.NotFound
        }
        if (rawSize > maxBytes) {
            return PhotoSourceResult.TooLarge
        }

        val resolvedName = rawName?.takeIf { it.isNotBlank() } ?: "photo_$photoId.jpg"
        val resolvedMime = rawMime?.takeIf { it.isNotBlank() } ?: DEFAULT_MIME_TYPE
        val resolver = context.contentResolver

        return PhotoSourceResult.Ready(
            object : TransferSource {
                override val filename: String = resolvedName
                override val mimeType: String = resolvedMime
                override val sizeBytes: Long = rawSize
                override val photoId: String = photoId

                override fun openInputStream(): InputStream =
                    resolver.openInputStream(uri)
                        ?: throw FileNotFoundException("Unable to open photo $photoId")
            },
        )
    }

    fun openTransferSource(photoId: String): TransferSource? =
        (openPhotoSource(photoId) as? PhotoSourceResult.Ready)?.source

    fun startObserving(onChanged: (String) -> Unit) {
        synchronized(observerLock) {
            if (contentObserver != null) return
            val runnable = object : Runnable {
                override fun run() {
                    synchronized(observerLock) {
                        if (debounceRunnable !== this) return
                    }
                    onChanged(REASON_MEDIA_STORE_CHANGED)
                }
            }
            val observer = object : ContentObserver(mainHandler) {
                override fun onChange(selfChange: Boolean) {
                    onChange(selfChange, null)
                }

                override fun onChange(selfChange: Boolean, uri: Uri?) {
                    synchronized(observerLock) {
                        if (contentObserver !== this) return
                        mainHandler.removeCallbacks(runnable)
                        mainHandler.postDelayed(runnable, OBSERVER_DEBOUNCE_MS)
                    }
                }
            }
            debounceRunnable = runnable
            contentObserver = observer
            try {
                context.contentResolver.registerContentObserver(
                    MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
                    true,
                    observer,
                )
            } catch (e: Exception) {
                contentObserver = null
                debounceRunnable = null
                throw e
            }
        }
    }

    fun stopObserving() {
        synchronized(observerLock) {
            debounceRunnable?.let { mainHandler.removeCallbacks(it) }
            debounceRunnable = null
            val observer = contentObserver ?: return
            contentObserver = null
            runCatching {
                context.contentResolver.unregisterContentObserver(observer)
            }
        }
    }

    private fun errorThumbnail(photoId: String, error: String): PhotoThumbnailResponsePayload =
        PhotoThumbnailResponsePayload(
            photoId = photoId,
            mimeType = "",
            width = 0,
            height = 0,
            dataB64 = "",
            error = error,
        )

    companion object {
        const val OBSERVER_DEBOUNCE_MS = 750L
        const val REASON_MEDIA_STORE_CHANGED = "media_store_changed"
        private const val DEFAULT_MIME_TYPE = "image/jpeg"
        private const val THUMB_MIME_TYPE = "image/jpeg"
    }
}
