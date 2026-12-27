package com.example.digitalselection.offline

import com.google.gson.JsonParser
import java.security.MessageDigest
import java.util.concurrent.CancellationException
import kotlin.math.ceil

data class GapCase(val id: String, val category: String, val kind: String, val sources: List<String>,
                   val input: GapInput, val expected: Set<String>)
data class GapSuite(val name: String, val hash: String, val labelOrigin: String, val cases: List<GapCase>) {
    companion object {
        fun parse(name: String, raw: ByteArray): GapSuite {
            val doc = JsonParser.parseString(raw.decodeToString()).asJsonObject
            require(doc["version"].asInt == 1)
            val sourceIds = doc["sources"].asJsonArray.map { it.asJsonObject["id"].asString }.toSet()
            val cases = doc["cases"].asJsonArray.map { element ->
                val item = element.asJsonObject
                fun strings(key: String) = item[key].asJsonArray.map { it.asString }
                val keys = strings("required")
                val expected = strings("expected")
                val sources = strings("sources")
                require(keys.containsAll(expected) && expected.distinct() == expected)
                require(sources.isNotEmpty() && sourceIds.containsAll(sources))
                val fields = keys.associateWith { key ->
                    val value = requireNotNull(item["input"].asJsonObject[key])
                    if (value.isJsonNull) null else value.asString
                }
                GapCase(item["id"].asString, item["category"].asString, item["kind"].asString, sources,
                    GapInput(item["product"].asString, keys, fields), expected.toSet())
            }
            require(cases.isNotEmpty() && cases.distinctBy { it.id }.size == cases.size)
            val hash = MessageDigest.getInstance("SHA-256").digest(raw).joinToString("") { "%02x".format(it) }
            return GapSuite(name, hash, doc["label_origin"].asString, cases)
        }
    }
}

data class GapAttempt(val missing: Set<String>?, val nanos: Long, val error: String? = null)
data class GapRow(val case: GapCase, val rule: GapAttempt, val model: GapAttempt?)
data class GapStats(val completed: Int, val failures: Int, val hits: Int, val missed: Int, val falseAlarms: Int,
                    val exact: Int, val p50Nanos: Long?, val p95Nanos: Long?, val totalNanos: Long)

fun gapStats(rows: List<GapRow>, model: Boolean): GapStats {
    val times = mutableListOf<Long>()
    var hits = 0; var missed = 0; var extra = 0; var exact = 0; var failures = 0; var total = 0L
    for (row in rows) {
        val attempt = if (model) row.model ?: continue else row.rule
        total += attempt.nanos
        val found = attempt.missing
        if (found == null) { failures++; continue }
        val expected = row.case.expected
        hits += found.intersect(expected).size
        missed += (expected - found).size
        extra += (found - expected).size
        if (found == expected) exact++
        times += attempt.nanos
    }
    times.sort()
    fun percentile(q: Double) = times.getOrNull(ceil(q * times.size).toInt() - 1)
    return GapStats(times.size, failures, hits, missed, extra, exact, percentile(.50), percentile(.95), total)
}

data class GapReport(
    val suite: String, val sha256: String, val labelOrigin: String, val device: String,
    val modelName: String?, val loadingNanos: Long?, val requested: Int,
    val rows: List<GapRow> = emptyList(), val status: String = "running",
    val checker: String = GapCheck.version, val startedAt: String = java.time.Instant.now().toString(),
    val warmStart: Boolean? = null
) {
    fun export(): Map<String, Any> {
        val pairs = rows.filter { it.model?.missing != null && it.rule.missing != null }
        return mapOf("run" to this, "ruleAll" to gapStats(rows, false), "modelAll" to gapStats(rows, true),
            "pairedRule" to gapStats(pairs, false), "pairedModel" to gapStats(pairs, true),
            "byKind" to pairs.groupBy { it.case.kind }.mapValues { (_, group) ->
                mapOf("rule" to gapStats(group, false), "model" to gapStats(group, true))
            })
    }
}

suspend fun measureGaps(check: suspend () -> Set<String>): GapAttempt {
    val start = System.nanoTime()
    return try {
        val found = check()
        GapAttempt(found, System.nanoTime() - start)
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        GapAttempt(null, System.nanoTime() - start, e.javaClass.simpleName)
    }
}
