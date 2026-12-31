package com.example.digitalselection.model

import java.math.BigDecimal
import java.time.Duration
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private val quoteLifetime = Duration.ofMinutes(5)

/** Same inclusive window as the API. Never round down fractional seconds. */
internal fun freshQuoteAt(timestamp: String, now: Instant): Boolean = runCatching {
    val age = Duration.between(OffsetDateTime.parse(timestamp).toInstant(), now)
    !age.isNegative && age <= quoteLifetime
}.getOrDefault(false)

data class PriceQuote(
    val key: String, val amount: BigDecimal, val currency: String, val productId: String?,
    val documentId: String, val sku: String?, val seller: String?, val market: String?,
    val availability: String?, val validUntil: String?, val selection: String,
    val collectedAt: String, val freshness: String, val sourceUrl: String?, val refs: List<EvidenceRef>, val assetId: String? = null, val ocrRevision: Int? = null, val quoteKind: String = "public_listing",
    val configuration: String? = null,
) {
    fun isStale(now: Instant = Instant.now()): Boolean =
        freshness == "stale_snapshot" || !freshQuoteAt(collectedAt, now)
}

data class JdObservedPrice(val amount: BigDecimal, val title: String, val observedAt: String, val label: String = "页面显示价")

data class PriceReport(val taskId: String, val runId: String, val revision: Int, val quotes: List<PriceQuote>, val notices: List<String>)
data class ReviewMeasurement(val targets: List<String>, val evidence: Evidence)
data class ReviewReport(val taskId: String, val runId: String, val revision: Int, val measurements: List<ReviewMeasurement>, val notices: List<String>)
data class VideoPart(val page: Int, val cid: Long?, val durationSeconds: Int)

data class VideoSource(val documentId: String, val targets: List<String>, val bvid: String, val title: String,
    val uploader: String, val uploaderId: String, val publisher: String?, val identityBasis: String,
    val publishedAt: String?, val collectedAt: String, val url: String, val durationSeconds: Int, val partCount: Int, val subtitleStatus: String, val coverUrl: String? = null,
    val parts: List<VideoPart> = emptyList())
data class VideoReport(val taskId: String, val runId: String, val revision: Int, val videos: List<VideoSource>)

fun localTimestamp(raw: String?): String = raw?.let {
    runCatching { OffsetDateTime.parse(it).atZoneSameInstant(ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm")) }.getOrDefault(it)
} ?: "未披露"

/** Prefer the published result's exact metric and evidence revision, not an inferred label from its unit. */
fun reviewMetricTitle(result: AnalysisResult, evidence: Evidence): String {
    val ref = EvidenceRef(evidence.id, evidence.version)
    val published = result.blocks.filterIsInstance<ResultBlock.Metric>().firstOrNull { block ->
        block.metricId == evidence.metric && block.data.any { ref in it.basis.refs }
    }
    if (published != null) return published.title
    val cs = evidence.conditionValues
    val label = when (evidence.metric) {
        "battery_runtime_socpk_5" -> "整机续航 · 5.0"
        "charging_duration_full" -> "来源标注充满时长"
        else -> when (cs["anc"]) { "on" -> "降噪开启"; "off" -> "降噪关闭"; else -> cs["test_protocol"] ?: "测试条件见原文" }
    }
    return "${cs["publisher"] ?: "测评媒体"} · $label"
}

fun measuredDuration(value: Value?): String {
    val number = (value as? Value.Number)?.takeIf { it.unit == "min" && it.amount >= 0 && it.amount.isFinite() }?.amount
        ?: return value?.display() ?: "暂无数据"
    if (number % 1.0 != 0.0) {
        val hours = (number / 60).toLong()
        val remainder = BigDecimal.valueOf(number).remainder(BigDecimal.valueOf(60)).stripTrailingZeros().toPlainString()
        return if (hours > 0) "${hours}小时${remainder}分" else "${remainder}分"
    }
    val minutes = number.toLong()
    return "${minutes / 60}小时${minutes % 60}分"
}

fun PriceQuote.statusText(now: Instant = Instant.now()): String = when (selection) {
    "not_total_price" -> "分期或定金，不作为整价"
    "unknown_terms" -> "金额性质未确认，不参与整价比较"
    "screenshot_confirmed" -> "图中报价 · 截图时间未核实"
    "expired" -> "报价已过期"
    "ambiguous_offer" -> "存在多个报价，未选定"
    "sku_mismatch" -> "配置不匹配"
    "invalid_validity" -> "有效期无法核实"
    else -> if (isStale(now)) "历史标价 · 建议刷新" else "5分钟内采集 · 网页标价"
}
