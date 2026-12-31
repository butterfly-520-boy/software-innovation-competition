package com.example.digitalselection

import com.example.digitalselection.data.ContractJson
import com.example.digitalselection.model.*
import org.junit.Assert.*
import org.junit.Test

/** Public publisher snapshot replay through actual loopback HTTP, not hand-filled device facts. */
class ProfessionalEvidenceParserTest {
    private fun read(name: String) = javaClass.classLoader!!
        .getResource("contracts/actual-professional-camera-$name.json")!!.readText()
    @Test fun layersExposeTheirOwnReferencesNotAnOverallScore() {
        val result = ContractJson.result(read("result"))
        val matrix = result.blocks.filterIsInstance<ResultBlock.Matrix>()
            .single { it.id == "professional_evidence_coverage" }
        val refs = matrix.rows.associate { row -> row.capabilityId to row.cells.single().basis.refs.toSet() }
        assertEquals(setOf("official_metrics", "sample_metrics"), refs.keys)
        assertTrue(refs.values.all { it.isNotEmpty() && result.declaredEvidence.containsAll(it) })
        assertTrue(refs.getValue("sample_metrics").intersect(refs.getValue("official_metrics")).isEmpty())
        val reviews = ContractJson.reviews(read("reviews")).measurements
        assertEquals(reviews.map { EvidenceRef(it.evidence.id, it.evidence.version) }.toSet(), refs["sample_metrics"])
    }

    @Test fun rollingShutterIsMillisecondsPerModeNotBatteryMinutesOrACombinedRanking() {
        val result = ContractJson.result(read("result"))
        val measurements = ContractJson.reviews(read("reviews")).measurements
        assertEquals(setOf("cined_rolling_shutter_4k25", "cined_rolling_shutter_4k120"), measurements.map { it.evidence.metric }.toSet())
        for ((targets, evidence) in measurements) {
            assertEquals(listOf(result.alternatives.single().productId), targets)
            val title = reviewMetricTitle(result, evidence)
            assertTrue(title.contains("CineD") && title.contains(if (evidence.metric.endsWith("120")) "120p" else "25p"))
            assertTrue(measuredDuration(evidence.value).endsWith(" ms"))
            assertTrue(evidence.conditionValues.getValue("tested_model").isNotBlank())
            assertTrue(evidence.conditionValues.getValue("test_configuration").isNotBlank())
            assertEquals("unknown", result.blocks.filterIsInstance<ResultBlock.Metric>().single { it.metricId==evidence.metric }.comparable)
        }
    }
}
