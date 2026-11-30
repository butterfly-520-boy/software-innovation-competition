package com.example.digitalselection.shopping

import android.accessibilityservice.AccessibilityService
import android.graphics.Bitmap
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import java.io.ByteArrayOutputStream

internal const val JD_PACKAGE = "com.jingdong.app.mall"

internal data class JdProduct(
    val key: String,
    val title: String?,
    val displayedPrice: String?,
    val frame: ByteArray?,
    val capturedAt: Long
)

internal data class JdReaderState(
    val connected: Boolean = false,
    val monitoring: Boolean = false,
    val products: List<JdProduct> = emptyList(),
    val status: String? = null
)

internal object JdReader {
    private val mutable = MutableStateFlow(JdReaderState())
    val state = mutable.asStateFlow()

    fun connect(connected: Boolean) {
        mutable.update { it.copy(connected = connected, monitoring = it.monitoring && connected) }
    }

    fun setMonitoring(on: Boolean) {
        mutable.update {
            if (on && it.connected) it.copy(monitoring = true, status = null)
            else it.copy(monitoring = false)
        }
    }

    fun clear() = mutable.update { it.copy(products = emptyList()) }

    fun remember(product: JdProduct) {
        mutable.update { current ->
            if (!current.monitoring) current else {
                val previous = current.products.firstOrNull { it.key == product.key }
                val refreshed = product.copy(frame = product.frame ?: previous?.frame)
                current.copy(products = (listOf(refreshed) + current.products.filterNot { it.key == product.key }).take(8), status = null)
            }
        }
    }
}

internal data class JdText(val text: String, val resourceId: String = "")
internal data class JdFields(val title: String?, val price: String?)

private val pricePattern = Regex("""(?:[¥￥]\s*|(?:京东价|到手价|券后价|售价)\s*[:：]?\s*)(\d{1,6}(?:\.\d{1,2})?)""")
private val electronics = Regex(
    """手机|平板|笔记本|电脑|耳机|音箱|显卡|相机|智能手表|显示器|iPhone|iPad|MacBook|ThinkPad|MateBook|Galaxy|Redmi|Xiaomi|AirPods|WH-[A-Z0-9]|EOS|ROG|vivo|OPPO|一加|华为|荣耀|小米|佳能|索尼|富士|联想|尼康|大疆""",
    RegexOption.IGNORE_CASE
)
private val purchaseControls = Regex("""加入购物车|加入购物袋|加购物车|立即购买|立即下单|立即抢购|到货通知|立即预约|去购买""")
private val privatePage = setOf("确认订单", "提交订单", "选择收货地址", "编辑收货地址", "支付密码", "支付方式", "我的订单", "验证码")

internal fun extractJdFields(texts: List<JdText>, knownDetail: Boolean = false): JdFields? {
    if (texts.any { it.text in privatePage }) return null
    if (!knownDetail && texts.none { purchaseControls.containsMatchIn(it.text) }) return null
    val title = texts
        .filter { it.text.length in 5..200 && electronics.containsMatchIn(it.text) && !purchaseControls.containsMatchIn(it.text) }
        .maxByOrNull {
            val id = it.resourceId.lowercase()
            (if (id.contains("title") || id.contains("name")) 500 else 0) + it.text.length.coerceAtMost(100)
        }?.text
    val candidates = texts.filterNot { Regex("每期|分期|定金|每月|月供|立减|已省|省下|优惠券").containsMatchIn(it.text) }
    val labelled = candidates.filter { Regex("京东价|到手价|券后价|售价").containsMatchIn(it.text) }
    val price = (labelled.ifEmpty { candidates })
        .mapNotNull { pricePattern.find(it.text)?.groupValues?.get(1) }
        .distinct().singleOrNull()
    return JdFields(title, price)
}

/** Observes visible JD product details only while an explicit in-app monitoring session is on. */
class JdProductReaderService : AccessibilityService() {
    private val handler = Handler(Looper.getMainLooper())
    private var scheduled = false
    private var detailWindow: Int? = null
    private var lastDiagnostic: String? = null
    private val inspect = Runnable {
        scheduled = false
        inspectProduct()
    }

    override fun onServiceConnected() {
        JdReader.connect(true)
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        if (event?.packageName?.toString() != JD_PACKAGE || !JdReader.state.value.monitoring) return
        val className = event.className?.toString().orEmpty()
        if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) {
            if (className.contains("ProductDetailActivity", ignoreCase = true)) detailWindow = event.windowId
            else if (className.startsWith("com.jd") && className.endsWith("Activity")) detailWindow = null
        }
        if (scheduled) return
        scheduled = true
        handler.postDelayed(inspect, 650)
    }

    override fun onInterrupt() {
        handler.removeCallbacks(inspect)
        scheduled = false
        JdReader.setMonitoring(false)
    }

    override fun onDestroy() {
        onInterrupt()
        JdReader.connect(false)
        super.onDestroy()
    }

    private fun inspectProduct() {
        if (!JdReader.state.value.monitoring) return
        val root = rootInActiveWindow ?: return
        if (root.packageName?.toString() != JD_PACKAGE) return
        val window = windows.firstOrNull { it.id == root.windowId && it.type == AccessibilityWindowInfo.TYPE_APPLICATION }
        val texts = visibleTexts(root)
        val knownDetail = detailWindow == root.windowId ||
            root.className?.toString()?.contains("ProductDetailActivity", ignoreCase = true) == true
        val fields = extractJdFields(texts, knownDetail)
        val outcome = "detail=$knownDetail texts=${texts.size} candidate=${fields?.title != null} window=${window != null}"
        if (outcome != lastDiagnostic) {
            Log.i("JdProductReader", outcome)
            lastDiagnostic = outcome
        }
        if (fields == null) return
        val title = fields.title
        val key = title?.lowercase()?.filterNot(Char::isWhitespace)?.take(180) ?: "jd-visual"
        val previous = JdReader.state.value.products.firstOrNull { it.key == key }
        val now = System.currentTimeMillis()
        if (previous != null && previous.displayedPrice == fields.price && now - previous.capturedAt < 12_000L) return
        val product = JdProduct(key, title, fields.price, null, now)
        if (title != null) JdReader.remember(product)
        if (Build.VERSION.SDK_INT >= 34 && window != null) {
            takeScreenshotOfWindow(window.id, mainExecutor, object : TakeScreenshotCallback {
                override fun onSuccess(screenshot: ScreenshotResult) {
                    val buffer = screenshot.hardwareBuffer
                    try {
                        if (!JdReader.state.value.monitoring || rootInActiveWindow?.packageName?.toString() != JD_PACKAGE) return
                        val native = Bitmap.wrapHardwareBuffer(buffer, screenshot.colorSpace) ?: return
                        try {
                            val software = native.copy(Bitmap.Config.ARGB_8888, false) ?: return
                            try {
                                val width = minOf(software.width, 840)
                                val height = (software.height.toLong() * width / software.width).toInt().coerceAtLeast(1)
                                val scaled = Bitmap.createScaledBitmap(software, width, height, true)
                                try {
                                    val bytes = ByteArrayOutputStream().use { out ->
                                        if (!scaled.compress(Bitmap.CompressFormat.JPEG, 84, out)) return
                                        out.toByteArray()
                                    }
                                    val newest = JdReader.state.value.products.firstOrNull { it.key == key }
                                    if (newest == null || newest.capturedAt <= now) JdReader.remember(product.copy(frame = bytes))
                                } finally {
                                    if (scaled !== software) scaled.recycle()
                                }
                            } finally {
                                software.recycle()
                            }
                        } finally {
                            native.recycle()
                        }
                    } finally {
                        buffer.close()
                    }
                }

                override fun onFailure(errorCode: Int) {
                    Log.i("JdProductReader", "product window preview unavailable, code=$errorCode")
                }
            })
        }
    }

    private fun visibleTexts(root: AccessibilityNodeInfo): List<JdText> {
        val queue = ArrayDeque<AccessibilityNodeInfo>().apply { add(root) }
        val result = ArrayList<JdText>()
        var visited = 0
        while (queue.isNotEmpty() && visited++ < 450) {
            val node = queue.removeFirst()
            if (node.packageName?.toString() != JD_PACKAGE) continue
            if (node.isVisibleToUser && !node.isPassword && !node.isEditable) {
                sequenceOf(node.text, node.contentDescription)
                    .mapNotNull { it?.toString()?.trim()?.takeIf(String::isNotBlank) }
                    .distinct()
                    .filter { it.length <= 220 }
                    .forEach { result += JdText(it, node.viewIdResourceName.orEmpty()) }
            }
            repeat(minOf(node.childCount, 80)) { index ->
                if (queue.size < 450) node.getChild(index)?.let(queue::add)
            }
        }
        return result.distinct()
    }
}
