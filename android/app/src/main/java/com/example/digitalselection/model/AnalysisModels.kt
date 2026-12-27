package com.example.digitalselection.model

import java.math.BigDecimal

data class EvidenceRef(val id: String, val version: Int)
data class Alternative(val id: String, val label: String, val productId: String = "", val variantId: String? = null)
data class Basis(val method: String?, val refs: List<EvidenceRef>, val kind: String = if (method != null) "calculation" else if (refs.isEmpty()) "unavailable" else "evidence")

sealed interface Value {
    data class Number(val amount: Double, val unit: String) : Value
    data class Money(val amount: BigDecimal, val currency: String) : Value
    data class Text(val text: String) : Value
    data class Flag(val enabled: Boolean) : Value
    data class Missing(val reason: String) : Value
}

fun Value.display(): String = when (this) {
    is Value.Number -> "${BigDecimal.valueOf(amount).stripTrailingZeros().toPlainString()} $unit"
    is Value.Money -> "${amount.stripTrailingZeros().toPlainString()} $currency"
    is Value.Text -> text
    is Value.Flag -> if (enabled) "支持" else "不支持"
    is Value.Missing -> "暂无数据"
}

fun Value.numeric(): Double? = when (this) {
    is Value.Number -> amount
    is Value.Money -> amount.toDouble()
    else -> null
}

data class Datum(val alternativeId: String, val value: Value, val basis: Basis)
data class Point(val x: Double, val y: Double?)
data class Series(val alternativeId: String, val points: List<Point>, val basis: Basis)
data class MatrixRow(val label: String, val cells: List<Datum>, val capabilityId: String = "")

sealed interface ResultBlock {
    val id: String
    val title: String
    data class Summary(override val id: String, override val title: String, val claims: List<String>, val refs: List<EvidenceRef>) : ResultBlock
    data class Metric(override val id: String, override val title: String, val metricId: String, val unit: String,
                      val comparable: String, val conditions: String, val data: List<Datum>) : ResultBlock
    data class Curve(override val id: String, override val title: String, val xLabel: String, val xUnit: String,
                     val yLabel: String, val yUnit: String, val comparable: String, val conditions: String,
                     val series: List<Series>, val metricId: String = "") : ResultBlock
    data class Matrix(override val id: String, override val title: String, val rows: List<MatrixRow>) : ResultBlock
    data class Issues(override val id: String, override val title: String, val messages: List<String>) : ResultBlock
    data class Unsupported(override val id: String, override val title: String) : ResultBlock
}

data class AnalysisResult(val id: String, val taskId: String, val revision: Int, val runId: String,
                          val mode: String, val partial: Boolean, val alternatives: List<Alternative>, val blocks: List<ResultBlock>,
                          val declaredEvidence: Set<EvidenceRef> = emptySet()) {
    fun label(id: String) = alternatives.firstOrNull { it.id == id }?.label ?: id
}

data class Confirmation(val message: String, val productIds: List<String>)
data class Run(val id: String, val taskId: String, val revision: Int, val state: String, val stage: String,
               val resultId: String?, val pollAfterMs: Long, val confirmations: List<Confirmation>, val issues: List<String>)
data class SourceDocument(val id: String, val url: String?, val platform: String?, val status: String, val message: String, val sku: String?, val title: String?, val collectedAt: String?, val origin: String = "user_input", val assetId: String? = null, val ocrRevision: Int? = null)

data class ComparisonInput(val index: Int, val label: String)
data class Task(val id: String, val revision: Int, val run: Run, val latestResultId: String?, val resultIsCurrent: Boolean, val budget: String? = null, val sources: List<SourceDocument> = emptyList(), val dataMode: String = "mock", val comparisonInputs: List<ComparisonInput> = emptyList())
data class Product(val id: String, val label: String, val variantId: String?)
data class Evidence(val id: String, val version: Int, val metric: String, val value: Value?, val description: String,
                    val conditions: List<String>, val sourceTitle: String, val sourceUrl: String?, val location: String,
                    val evidenceType: String, val reviewState: String, val conditionValues: Map<String, String> = emptyMap(), val collectedAt: String? = null, val assetId: String? = null, val bbox: List<Double>? = null)

enum class DemoScenario(val wire: String, val label: String) {
    SINGLE("single_product", "单品解读"), SAME("same_category", "同类对比"), CROSS("cross_category", "跨类方案"),
    CONFIRM("needs_confirmation", "信息待确认"), PARTIAL("partial_source_failure", "来源缺失")
}

fun parseBudget(raw: String): String? {
    val text = raw.trim()
    if (text.isEmpty()) return null
    require(Regex("^(0|[1-9][0-9]{0,11})(\\.[0-9]{1,2})?$").matches(text)) { "预算请输入非负金额，最多两位小数" }
    return text
}

fun segmentPoints(points: List<Point>): List<List<Point>> {
    val result = mutableListOf<List<Point>>()
    var current = mutableListOf<Point>()
    for (point in points) {
        if (point.y == null) {
            if (current.isNotEmpty()) result += current
            current = mutableListOf()
        } else current += point
    }
    if (current.isNotEmpty()) result += current
    return result
}
