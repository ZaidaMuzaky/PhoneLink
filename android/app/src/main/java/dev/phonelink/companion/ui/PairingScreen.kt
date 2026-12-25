package dev.phonelink.companion.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import com.google.zxing.BarcodeFormat
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.MultiFormatReader
import com.google.zxing.NotFoundException
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.common.HybridBinarizer
import dev.phonelink.companion.net.ControlClient
import dev.phonelink.companion.security.PairingPayload
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

enum class PairingMode {
    QR,
    MANUAL,
}

private data class PendingSasPrompt(
    val code: String,
    val deferred: CompletableDeferred<Boolean>,
)

@Composable
fun PairingScreen(
    controlClient: ControlClient,
    onPaired: () -> Unit,
    onBackToOnboarding: () -> Unit,
    modifier: Modifier = Modifier,
    initialMode: PairingMode = PairingMode.QR,
    backLabel: String = "Back",
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var mode by rememberSaveable { mutableStateOf(initialMode) }
    var isPairing by remember { mutableStateOf(false) }
    var statusMessage by remember { mutableStateOf<String?>(null) }
    var errorMessage by remember { mutableStateOf<String?>(null) }

    var hasCameraPermission by remember {
        mutableStateOf(
            ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) ==
                PackageManager.PERMISSION_GRANTED,
        )
    }
    val cameraPermissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestPermission(),
    ) { granted ->
        hasCameraPermission = granted
        if (!granted) {
            errorMessage = "Camera permission is required for QR scanning. You can also use Manual Code."
        }
    }

    val isProcessingQr = remember { AtomicBoolean(false) }

    BackHandler(enabled = !isPairing) { onBackToOnboarding() }

    // Manual pairing state
    var ipInput by rememberSaveable { mutableStateOf("") }
    var portInput by rememberSaveable { mutableStateOf("54870") }
    var codeInput by rememberSaveable { mutableStateOf("") }

    // Both-side SAS verification dialog state
    var pendingSas by remember { mutableStateOf<PendingSasPrompt?>(null) }

    DisposableEffect(Unit) {
        onDispose {
            pendingSas?.deferred?.complete(false)
            pendingSas = null
        }
    }

    pendingSas?.let { prompt ->
        AlertDialog(
            onDismissRequest = {
                pendingSas = null
                prompt.deferred.complete(false)
            },
            title = { Text("Confirm Verification Code") },
            text = {
                Column(
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text(
                        text = "Verify that this 6-digit code matches the code shown on your Fedora desktop, then confirm on both devices.",
                        style = MaterialTheme.typography.bodyMedium,
                    )
                    Text(
                        text = prompt.code,
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        fontSize = 32.sp,
                        letterSpacing = 6.sp,
                        color = MaterialTheme.colorScheme.primary,
                    )
                }
            },
            confirmButton = {
                Button(
                    onClick = {
                        pendingSas = null
                        statusMessage = "Waiting for desktop confirmation…"
                        prompt.deferred.complete(true)
                    },
                ) {
                    Text("Codes Match")
                }
            },
            dismissButton = {
                OutlinedButton(
                    onClick = {
                        pendingSas = null
                        prompt.deferred.complete(false)
                    },
                ) {
                    Text("Cancel")
                }
            },
        )
    }

    Column(
        modifier = modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "Pair Desktop",
                style = MaterialTheme.typography.headlineMedium,
                fontWeight = FontWeight.SemiBold,
            )
            TextButton(onClick = onBackToOnboarding, enabled = !isPairing) {
                Text(backLabel)
            }
        }

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            FilterChip(
                selected = mode == PairingMode.QR,
                onClick = {
                    if (!isPairing) {
                        mode = PairingMode.QR
                        errorMessage = null
                        statusMessage = null
                        isProcessingQr.set(false)
                    }
                },
                label = { Text("Scan QR") },
            )
            FilterChip(
                selected = mode == PairingMode.MANUAL,
                onClick = {
                    if (!isPairing) {
                        mode = PairingMode.MANUAL
                        errorMessage = null
                        statusMessage = null
                    }
                },
                label = { Text("Manual Code") },
            )
        }

        if (statusMessage != null) {
            Card(
                modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(
                    containerColor = MaterialTheme.colorScheme.secondaryContainer,
                ),
            ) {
                Row(
                    modifier = Modifier.padding(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    if (isPairing) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(20.dp),
                            strokeWidth = 2.dp,
                        )
                    }
                    Text(
                        text = statusMessage!!,
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSecondaryContainer,
                    )
                }
            }
        }

        if (errorMessage != null) {
            Card(
                modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(
                    containerColor = MaterialTheme.colorScheme.errorContainer,
                ),
            ) {
                Column(
                    modifier = Modifier.padding(12.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        text = errorMessage!!,
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onErrorContainer,
                    )
                    if (mode == PairingMode.QR && !isPairing) {
                        OutlinedButton(
                            onClick = {
                                errorMessage = null
                                isProcessingQr.set(false)
                            },
                        ) {
                            Text("Scan Again")
                        }
                    }
                }
            }
        }

        when (mode) {
            PairingMode.QR -> {
                if (!hasCameraPermission) {
                    Card(
                        modifier = Modifier.fillMaxWidth(),
                        colors = CardDefaults.cardColors(
                            containerColor = MaterialTheme.colorScheme.surfaceVariant,
                        ),
                    ) {
                        Column(
                            modifier = Modifier.padding(16.dp),
                            verticalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            Text(
                                text = "Camera Permission Needed",
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.Medium,
                            )
                            Text(
                                text = "PhoneLink uses your camera only on demand to scan the QR code displayed on your Fedora desktop.",
                                style = MaterialTheme.typography.bodyMedium,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                            Button(
                                onClick = {
                                    cameraPermissionLauncher.launch(Manifest.permission.CAMERA)
                                },
                            ) {
                                Text("Grant Camera Permission")
                            }
                        }
                    }
                } else {
                    Text(
                        text = "Point your camera at the QR code in the PhoneLink desktop window.",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    CameraQrPreview(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(340.dp),
                        onQrTextDecoded = { rawText ->
                            if (!isProcessingQr.compareAndSet(false, true)) return@CameraQrPreview
                            val parsed = PairingPayload.parse(rawText)
                            if (parsed.isFailure) {
                                errorMessage = "Invalid PhoneLink QR code: ${parsed.exceptionOrNull()?.message}"
                                isProcessingQr.set(false)
                                return@CameraQrPreview
                            }
                            val payload = parsed.getOrThrow()
                            isPairing = true
                            errorMessage = null
                            statusMessage = "Pairing with ${payload.host}…"
                            scope.launch {
                                val result = controlClient.pairWithQr(payload)
                                isPairing = false
                                if (result.isSuccess) {
                                    statusMessage = "Paired with ${payload.host}"
                                    onPaired()
                                } else {
                                    statusMessage = null
                                    errorMessage = result.exceptionOrNull()?.message
                                        ?: "QR pairing failed"
                                }
                            }
                        },
                    )
                }
            }

            PairingMode.MANUAL -> {
                Text(
                    text = "Enter the IP address, port, and 6-digit pairing code shown on your Fedora desktop.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )

                OutlinedTextField(
                    value = ipInput,
                    onValueChange = { ipInput = it.trim() },
                    label = { Text("Desktop IP Address") },
                    placeholder = { Text("192.168.1.42") },
                    singleLine = true,
                    enabled = !isPairing,
                    modifier = Modifier.fillMaxWidth(),
                )

                OutlinedTextField(
                    value = portInput,
                    onValueChange = { value -> portInput = value.filter { it.isDigit() }.take(5) },
                    label = { Text("Port") },
                    singleLine = true,
                    enabled = !isPairing,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    modifier = Modifier.fillMaxWidth(),
                )

                OutlinedTextField(
                    value = codeInput,
                    onValueChange = { value -> codeInput = value.filter { it.isDigit() }.take(6) },
                    label = { Text("6-Digit Pairing Code") },
                    placeholder = { Text("123456") },
                    singleLine = true,
                    enabled = !isPairing,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    modifier = Modifier.fillMaxWidth(),
                )

                Spacer(modifier = Modifier.height(4.dp))

                Button(
                    onClick = {
                        val ip = ipInput.trim()
                        val port = portInput.toIntOrNull()
                        val code = codeInput.trim()
                        if (ip.isBlank()) {
                            errorMessage = "Please enter the desktop IP address."
                            return@Button
                        }
                        if (port == null || port !in 1..65535) {
                            errorMessage = "Port must be between 1 and 65535."
                            return@Button
                        }
                        if (code.length != 6 || !code.all { it.isDigit() }) {
                            errorMessage = "Pairing code must be 6 digits."
                            return@Button
                        }

                        isPairing = true
                        errorMessage = null
                        statusMessage = "Connecting to $ip:$port…"
                        scope.launch {
                            val result = controlClient.pairManually(
                                ip = ip,
                                port = port,
                                code = code,
                                onVerificationCode = { sasCode ->
                                    val deferred = CompletableDeferred<Boolean>()
                                    withContext(Dispatchers.Main.immediate) {
                                        pendingSas = PendingSasPrompt(code = sasCode, deferred = deferred)
                                    }
                                    deferred.await()
                                },
                            )
                            isPairing = false
                            pendingSas?.deferred?.complete(false)
                            pendingSas = null
                            if (result.isSuccess) {
                                statusMessage = "Paired successfully!"
                                onPaired()
                            } else {
                                statusMessage = null
                                errorMessage = result.exceptionOrNull()?.message
                                    ?: "Manual pairing failed"
                            }
                        }
                    },
                    enabled = !isPairing,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text("Pair Manually")
                }
            }
        }
    }
}

@Composable
private fun CameraQrPreview(
    onQrTextDecoded: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    @Suppress("DEPRECATION")
    val lifecycleOwner = LocalLifecycleOwner.current
    val mainExecutor = remember(context) { ContextCompat.getMainExecutor(context) }
    val previewView = remember(context) { PreviewView(context) }
    val currentOnQrDecoded by rememberUpdatedState(onQrTextDecoded)

    DisposableEffect(lifecycleOwner, previewView) {
        val analysisExecutor = Executors.newSingleThreadExecutor()
        val cameraProviderFuture = ProcessCameraProvider.getInstance(context)
        cameraProviderFuture.addListener(
            {
                runCatching {
                    val cameraProvider = cameraProviderFuture.get()
                    val preview = Preview.Builder().build().apply {
                        setSurfaceProvider(previewView.surfaceProvider)
                    }
                    val analysis = ImageAnalysis.Builder()
                        .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                        .build()
                        .apply {
                            setAnalyzer(
                                analysisExecutor,
                                QrCodeImageAnalyzer { decoded ->
                                    mainExecutor.execute { currentOnQrDecoded(decoded) }
                                },
                            )
                        }
                    cameraProvider.unbindAll()
                    cameraProvider.bindToLifecycle(
                        lifecycleOwner,
                        CameraSelector.DEFAULT_BACK_CAMERA,
                        preview,
                        analysis,
                    )
                }
            },
            mainExecutor,
        )

        onDispose {
            if (cameraProviderFuture.isDone) {
                runCatching { cameraProviderFuture.get().unbindAll() }
            }
            analysisExecutor.shutdown()
        }
    }

    Box(modifier = modifier) {
        AndroidView(
            factory = { previewView },
            modifier = Modifier.fillMaxSize(),
        )
    }
}

private class QrCodeImageAnalyzer(
    private val onQrDecoded: (String) -> Unit,
) : ImageAnalysis.Analyzer {

    private val reader = MultiFormatReader().apply {
        setHints(
            mapOf(
                DecodeHintType.POSSIBLE_FORMATS to listOf(BarcodeFormat.QR_CODE),
            ),
        )
    }

    override fun analyze(image: ImageProxy) {
        try {
            val plane = image.planes.firstOrNull() ?: return
            val width = image.width
            val height = image.height
            if (width <= 0 || height <= 0) return

            val yBytes = extractYPlane(plane.buffer, plane.rowStride, width, height)
            val source = PlanarYUVLuminanceSource(
                yBytes,
                width,
                height,
                0,
                0,
                width,
                height,
                false,
            )
            val bitmap = BinaryBitmap(HybridBinarizer(source))
            val result = reader.decodeWithState(bitmap)
            val text = result.text
            if (!text.isNullOrBlank()) {
                onQrDecoded(text)
            }
        } catch (_: NotFoundException) {
            // No QR code in this frame.
        } catch (_: Exception) {
            // Ignore transient decode errors on malformed/blurry frames.
        } finally {
            reader.reset()
            image.close()
        }
    }

    private fun extractYPlane(
        buffer: java.nio.ByteBuffer,
        rowStride: Int,
        width: Int,
        height: Int,
    ): ByteArray {
        val dup = buffer.duplicate()
        dup.rewind()
        val yBytes = ByteArray(width * height)
        if (rowStride == width) {
            dup.get(yBytes, 0, minOf(yBytes.size, dup.remaining()))
        } else {
            val rowBuffer = ByteArray(rowStride)
            for (row in 0 until height) {
                val remaining = dup.remaining()
                if (remaining <= 0) break
                val toRead = minOf(rowStride, remaining)
                dup.get(rowBuffer, 0, toRead)
                val copyLen = minOf(width, toRead)
                System.arraycopy(rowBuffer, 0, yBytes, row * width, copyLen)
            }
        }
        return yBytes
    }
}
