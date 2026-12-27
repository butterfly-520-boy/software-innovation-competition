package com.example.digitalselection.offline

import com.example.digitalselection.model.*

/** Historical evidence only. Keep references outside the blind input, even for a missing or conflicting field. */
data class ArchiveCheck(val title: String, val input: GapInput, val refs: List<EvidenceRef>)

fun archiveChecks(result: AnalysisResult, audit: EvidenceAuditReport,
                  deviceChecks: Map<String, ArchiveCheck> = emptyMap()): List<ArchiveCheck> {
    require(result.mode == "live" && audit.resultId == result.id && audit.taskId == result.taskId &&
        audit.revision == result.revision && audit.runId == result.runId)
    val rows = result.blocks.filterIsInstance<ResultBlock.Matrix>().flatMap { it.rows }
    val tests = audit.groups.filter { it.metricId.startsWith("battery_runtime") || it.metricId == "charging_duration_full" }
    return result.alternatives.flatMap { item ->
        val fields = linkedMapOf<String, String?>()
        val refs = mutableListOf<EvidenceRef>()
        val specs = rows.filter { it.capabilityId in setOf("ram_gb", "storage_gb") }
        val itemCells = specs.mapNotNull { row ->
            row.cells.singleOrNull { it.alternativeId == item.id }?.let { row.capabilityId to it }
        }
        val computing = Regex("手机|笔记本|平板|iPhone|iPad|MacBook|Redmi|MatePad|Galaxy S|Find X|vivo X|ThinkPad", RegexOption.IGNORE_CASE)
        val hasRam = itemCells.any { it.first == "ram_gb" && it.second.value !is Value.Missing }
        for ((code, field) in listOf("storage_gb" to "storage", "ram_gb" to "ram")) {
            val cell = itemCells.singleOrNull { it.first == code }?.second
            if (!hasRam && !computing.containsMatchIn(item.label) && (cell == null || cell.value is Value.Missing)) continue
            val value = cell?.takeIf { it.basis.refs.isNotEmpty() }?.value
            fields[field] = when (value) {
                is Value.Text -> if (value.text.toIntOrNull() != null) value.text + " GB" else value.text
                is Value.Number -> value.display()
                else -> null
            }
            refs += cell?.basis?.refs.orEmpty()
        }
        val quotes = audit.groups.filter { it.metricId == "purchase_cost" }.flatMap { group ->
            group.records.filter { it.alternativeId == item.id }.map { it to group.rawConditions }
        }
        refs += quotes.map { it.first.ref }
        val quote = quotes.singleOrNull()
        fields["price"] = quote?.first?.display
        fields["terms"] = quote?.second?.let { it["quote_kind"] ?: it["price_kind"] }
        val tag = if (quotes.size > 1) "有多笔报价，需选定一笔" else "来源档案 · 配置与报价"
        val shopping = ArchiveCheck(tag, GapInput(item.label, fields.keys.toList(), fields), refs.distinct())
        // Never combine the conditions of two different tests into one apparently complete protocol.
        val methods = tests.groupBy { it.metricId }.flatMap { (_, groups) ->
            val related = groups.filter { g -> g.records.any { it.alternativeId == item.id } }
            related.ifEmpty { listOf(groups.first()) }.map { group ->
                val records = group.records.filter { it.alternativeId == item.id }
                val method = if (records.isEmpty()) null else group.rawConditions
                    .filterKeys { it in setOf("test_protocol", "sound_level", "system_version", "anc", "charger_power_w", "codec") }
                    .values.filterNot { it.isBlank() || it.contains("未披露") }.joinToString(" · ").ifBlank { null }
                ArchiveCheck(group.title, GapInput(item.label, listOf("protocol"), mapOf("protocol" to method)),
                    records.map { it.ref }.distinct())
            }
        }
        listOfNotNull(deviceChecks[item.id], shopping) + methods
    }
}
