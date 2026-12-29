package com.example.digitalselection.ui

import android.content.ClipboardManager
import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.example.digitalselection.data.IncomingShare
import com.example.digitalselection.data.readScreenshotBytes
import com.example.digitalselection.model.*
import com.example.digitalselection.shopping.JD_PACKAGE
import com.example.digitalselection.shopping.JdReader
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

internal class JdPriceLookup(
    val target: String?,
    val message: String?,
    val start: (Alternative) -> Unit,
    val stop: () -> Unit,
)

// Keep monitoring mounted across tab changes and offline archive visits.
@Composable
internal fun rememberJdPriceLookup(
    state: AnalysisState,
    controller: AnalysisCoordinator,
    onPermissionRequired: () -> Unit,
): JdPriceLookup {
    val context = LocalContext.current
    val result = state.result
    val jdReader by JdReader.state.collectAsStateWithLifecycle()
    var quoteTarget by rememberSaveable(controller) { mutableStateOf<String?>(null) }
    var quoteResultId by rememberSaveable(controller) { mutableStateOf<String?>(null) }
    var quoteStartedAt by rememberSaveable(controller) { mutableLongStateOf(0L) }
    var quoteMessage by remember(controller) { mutableStateOf<String?>(null) }
    LaunchedEffect(quoteTarget, quoteStartedAt) {
        if (quoteTarget == null) return@LaunchedEffect
        kotlinx.coroutines.delay((quoteStartedAt + 300_000L - System.currentTimeMillis()).coerceIn(0L, 300_000L))
        quoteTarget = null
        quoteMessage = "本次核价已超时，请再点一次「去京东核价」。"
        JdReader.setMonitoring(false)
    }
    LaunchedEffect(quoteTarget, jdReader.products, state.result?.id, state.resultIsCurrent) {
        val id = quoteTarget ?: return@LaunchedEffect
        val expected = quoteResultId
        if (!state.resultIsCurrent || expected == null || state.result?.id != expected) {
            quoteTarget = null
            quoteMessage = "对比已更新，请重新选择要核价的商品。"
            JdReader.setMonitoring(false)
            return@LaunchedEffect
        }
        val latest = jdReader.products.firstOrNull()?.takeIf { it.capturedAt >= quoteStartedAt } ?: return@LaunchedEffect
        if (controller.recordJdPrice(id, latest, expected)) {
            quoteTarget = null
            quoteMessage = null
            JdReader.setMonitoring(false)
        } else {
            quoteMessage = "尚未读到匹配的整机价，请在详情页选定同一型号和容量，并确认价格可见。"
        }
    }
    fun startJdPriceLookup(option: Alternative) {
        if (!jdReader.connected) {
            onPermissionRequired()
            return
        }
        val itemUrl = state.task?.sources.orEmpty().firstNotNullOfOrNull { source ->
            if (source.platform == "jd" && result?.acceptsObservation(option, source.title.orEmpty()) == true) {
                JdCatalogRoutes.productUrl(source.url) ?: source.sku?.takeIf { it.matches(Regex("[0-9]{6,16}")) }
                    ?.let { "https://item.jd.com/$it.html" }
            } else null
        }
        val deviceApp = context.packageManager.getLaunchIntentForPackage(JD_PACKAGE)
        val detail = itemUrl?.let { Intent(Intent.ACTION_VIEW, Uri.parse(it)).setPackage(JD_PACKAGE) }
        quoteTarget = option.id
        quoteResultId = result?.id
        quoteStartedAt = System.currentTimeMillis()
        JdReader.setMonitoring(true)
        val opened = listOfNotNull(detail, deviceApp).any { intent -> runCatching { context.startActivity(intent) }.isSuccess }
        if (opened) {
            quoteMessage = "在京东打开${option.label}的商品详情，再返回这里看页面价。"
        } else {
            quoteTarget = null
            quoteMessage = "尚未打开京东 App。"
            JdReader.setMonitoring(false)
        }
    }
    return JdPriceLookup(quoteTarget, quoteMessage, ::startJdPriceLookup) {
        quoteTarget = null
        quoteMessage = null
        JdReader.setMonitoring(false)
    }
}

internal class ImageImport(
    val openPicker: () -> Unit,
    val read: (Uri) -> Unit,
    val clipboard: () -> IncomingShare?,
)

@Composable
internal fun rememberImageImport(controller: AnalysisCoordinator, draft: CandidateDraft): ImageImport {
    val context = LocalContext.current
    fun importedLink(): IncomingShare? {
        val clip = context.getSystemService(ClipboardManager::class.java)?.primaryClip
        val text = clip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(context)?.toString().orEmpty()
        val value = IncomingShare.parse(text, origin = "clipboard")
        draft.importError = if (value?.url == null) "请先在购物软件复制有效商品链接。" else null
        return value?.takeIf { it.url != null }
    }
    val screenScope = rememberCoroutineScope()
    fun importImage(uri: Uri) {
        screenScope.launch {
            try {
                val (bytes, mime) = withContext(Dispatchers.IO) {
                    val resolver = context.contentResolver
                    val bytes = resolver.openInputStream(uri)?.use { readScreenshotBytes(it) } ?: error("图片无法读取")
                    bytes to (resolver.getType(uri)?.takeIf { it in listOf("image/png","image/jpeg","image/webp") }
                        ?: "application/octet-stream")
                }
                if (bytes.size > 10485760) {
                    draft.importError = "截图不能超过10MB。"
                    return@launch
                }
                draft.importError = null
                controller.importScreenshot(bytes, mime)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                draft.importError = "截图读取未完成：${error.message.orEmpty().take(80)}"
            }
        }
    }
    val screenshotPicker = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        uri?.let(::importImage)
    }
    val openImagePicker = {
        screenshotPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
    }
    return ImageImport(openImagePicker, ::importImage, ::importedLink)
}
