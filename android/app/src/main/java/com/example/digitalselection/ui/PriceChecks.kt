package com.example.digitalselection.ui

import com.example.digitalselection.model.*
import com.example.digitalselection.offline.ArchiveCheck
import com.example.digitalselection.offline.GapInput
import com.example.digitalselection.shopping.canCheckJdPhone
import com.example.digitalselection.shopping.MemorySpec
import com.example.digitalselection.shopping.matchesJdListing
import com.example.digitalselection.shopping.memorySpec
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneOffset

// Alternative IDs can be allocated by position. A reused row is not a product identity.
internal fun Alternative.sameListing(other: Alternative): Boolean =
    productId.isNotBlank() && productId == other.productId && variantId == other.variantId

internal fun AnalysisResult.listingMemory(item: Alternative): MemorySpec {
    val label = memorySpec(item.label)
    val cells = blocks.filterIsInstance<ResultBlock.Matrix>().flatMap { it.rows }
        .filter { it.capabilityId in setOf("storage_gb", "ram_gb") }
        .mapNotNull { row ->
            row.cells.firstOrNull { it.alternativeId == item.id && it.basis.method != "ifixit_model_ram" }
                ?.let { row.capabilityId to it.value }
        }
    var conflict = label.ambiguous
    fun size(field: String, named: Int?): Int? {
        val numbers = cells.filter { it.first == field }.mapNotNull { (_, value) ->
            when (value) {
                is Value.Text -> value.text.toIntOrNull()
                is Value.Number -> value.amount.toInt().takeIf { value.unit == "GB" && it.toDouble() == value.amount }
                is Value.Missing -> {
                    if ("冲突" in value.reason || "不一致" in value.reason) conflict = true
                    null
                }
                else -> null
            }
        }.plus(listOfNotNull(named)).distinct()
        if (numbers.size > 1) conflict = true
        return numbers.singleOrNull()
    }
    return MemorySpec(size("ram_gb", label.ram), size("storage_gb", label.storage), conflict)
}

internal fun AnalysisResult.acceptsObservation(item: Alternative, title: String): Boolean {
    if (!matchesJdListing(item.label, title)) return false
    val requested = listingMemory(item)
    val actual = memorySpec(title)
    return !requested.conflicts(actual) &&
        (requested.storage == null || requested.storage == actual.storage) &&
        (requested.ram == null || requested.ram == actual.ram)
}

internal fun JdObservedPrice.recent(now: Instant): Boolean = runCatching {
    val captured = Instant.parse(observedAt)
    !captured.isAfter(now) && !captured.isBefore(now.minusSeconds(300))
}.getOrDefault(false)

// Keep device observations separate from server evidence. Never persist raw page text or
// assign a server evidence ID to something that only appeared in the JD app.
internal fun AnalysisResult.deviceChecks(prices: Map<String, JdObservedPrice>): Map<String, ArchiveCheck> =
    alternatives.mapNotNull { item ->
        val observation = prices[item.id] ?: return@mapNotNull null
        if (!canCheckJdPhone(item.label) || !acceptsObservation(item, observation.title)) return@mapNotNull null
        val spec = memorySpec(observation.title)
        val fields = linkedMapOf(
            "storage" to spec.storage?.let { "$it GB" },
            "ram" to spec.ram?.let { "$it GB" },
            "price" to observation.amount.toPlainString() + " 元",
            "terms" to observation.label,
        )
        item.id to ArchiveCheck("京东页面记录 · ${localTimestamp(observation.observedAt)}",
            GapInput(item.label, fields.keys.toList(), fields), emptyList())
    }.toMap()

// The API treats date-only validity as inclusive through the end of the UTC day.
internal fun PriceQuote.blockReason(now: Instant): String? {
    if (selection != "single_offer") return statusText(now)
    if (amount.signum() <= 0) return "整价未核实"
    validUntil?.let { raw ->
        val end = runCatching {
            if (raw.length == 10) LocalDate.parse(raw).plusDays(1).atStartOfDay().toInstant(ZoneOffset.UTC).minusNanos(1)
            else runCatching { OffsetDateTime.parse(raw).toInstant() }
                .getOrElse { LocalDateTime.parse(raw).toInstant(ZoneOffset.UTC) }
        }.getOrNull() ?: return "有效期无法核实"
        if (end.isBefore(now)) return "报价已过期"
    }
    if (availability?.substringAfterLast('/')?.lowercase() in setOf("outofstock", "soldout", "discontinued", "无货", "售罄")) {
        return "来源标记缺货或停售"
    }
    if (freshness != "fresh_snapshot" || isStale(now)) return "历史标价 · 建议刷新"
    return null
}

internal fun PriceQuote.conflictsWith(result: AnalysisResult, item: Alternative): Boolean =
    result.listingMemory(item).conflicts(memorySpec(configuration.orEmpty()))

internal data class PriceChoice(
    val observed: JdObservedPrice? = null,
    val quote: PriceQuote? = null,
    val problem: String? = null,
) {
    val spec get() = memorySpec(observed?.title ?: quote?.configuration.orEmpty())
}

// Headline prices must represent one unambiguous configuration. Keep every original in the detail view.
internal fun AnalysisState.priceChoice(item: Alternative, now: Instant): PriceChoice {
    val current = result ?: return PriceChoice()
    if (!resultIsCurrent) return PriceChoice()
    val captured = observedJdPrices[item.id]
    if (captured != null && captured.recent(now) && current.acceptsObservation(item, captured.title)) {
        return PriceChoice(observed = captured)
    }
    val entries = prices?.quotes.orEmpty().filter { it.productId == item.productId }
    val candidates = entries.filter { it.currency == "CNY" && it.blockReason(now) == null && !it.conflictsWith(current, item) }
    val direct = candidates.filter { it.quoteKind == "public_listing" }
    val best = direct.ifEmpty { candidates.filter { it.quoteKind == "official_store" } }.distinctBy { it.key }
    return when {
        best.size == 1 -> PriceChoice(quote = best.single())
        best.size > 1 -> PriceChoice(problem = "点此核对多笔报价")
        captured != null && !captured.recent(now) -> PriceChoice(problem = "京东价需重读")
        captured != null || entries.any { it.conflictsWith(current, item) } -> PriceChoice(problem = "配置需核对")
        entries.isNotEmpty() -> PriceChoice(problem = "查看报价条件")
        else -> PriceChoice()
    }
}

internal fun priceGuidance(choices: List<PriceChoice>): List<String> {
    val messages = mutableListOf<String>()
    val usable = choices.filter { it.observed != null || it.quote != null }
    if (usable.size < choices.size) messages += "部分报价待核实，请在下方查看配置或重新查价。"
    val specs = usable.map { it.spec }
    if (specs.mapNotNull { it.storage }.distinct().size > 1) {
        messages += "机身存储不同，先选同一容量再比价。"
    }
    if (specs.mapNotNull { it.ram }.distinct().size > 1) {
        messages += "运行内存不同，请核对所选版本。"
    }
    if (specs.any { it.storage != null || it.ram != null } && specs.any { it.storage == null || it.ram == null }) {
        messages += "部分报价缺少运存或容量，机型参考不能代替商品配置。"
    }
    if (usable.map { it.observed?.label ?: it.quote?.quoteKind }.distinct().size > 1) {
        messages += "报价条件不同，价差不能当作优惠。"
    }
    val labels = usable.mapNotNull { it.observed?.label }.distinct()
    if (labels.any { it in setOf("补贴后价", "会员价", "券后价", "新人价", "到手价") }) {
        messages += "优惠资格待确认，请在京东核对地区、会员和领券要求。"
    }
    if (usable.mapNotNull { it.quote?.market }.distinct().size > 1) messages += "销售地区不同，需核对版本与税费。"
    return messages
}
