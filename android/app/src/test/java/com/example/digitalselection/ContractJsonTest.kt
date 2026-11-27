package com.example.digitalselection

import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import com.google.gson.JsonParser
import org.junit.Assert.*
import org.junit.Test

fun fixture(name: String): String = checkNotNull(object {}.javaClass.getResourceAsStream("/contracts/$name.json")).bufferedReader().use { it.readText() }

class ContractJsonTest {
    @Test fun parsesActualBackendResultFixtures() {
        for (name in listOf("same_result", "cross_result", "partial_result")) {
            val result = ContractJson.result(fixture(name))
            assertEquals("mock", result.mode)
            assertTrue(result.blocks.any { it is ResultBlock.Metric })
            assertTrue(result.blocks.any { it is ResultBlock.Matrix })
            assertFalse(result.alternatives.isEmpty())
        }
    }

    @Test fun moneyKeepsDecimalAndMissingPointsRemainGaps() {
        val result = ContractJson.result(fixture("same_result"))
        val cost = result.blocks.filterIsInstance<ResultBlock.Metric>().first { it.unit == "CNY" }
        assertEquals("4999.00", (cost.data.first().value as Value.Money).amount.toPlainString())
        val curve = result.blocks.filterIsInstance<ResultBlock.Curve>().first()
        assertNull(curve.series.first().points[2].y)
        assertEquals(2, segmentPoints(curve.series.first().points).size)
        assertTrue(result.blocks.filterIsInstance<ResultBlock.Matrix>().first().rows.first().cells.first().value is Value.Missing)
    }

    @Test fun rejectsMismatchedChartUnit() {
        val raw = JsonParser.parseString(fixture("same_result")).asJsonObject
        raw.getAsJsonObject("data").getAsJsonArray("blocks").first { it.asJsonObject.get("type").asString == "metric_comparison" }.asJsonObject.addProperty("unit", "g")
        assertThrows(ContractException::class.java) { ContractJson.result(raw.toString()) }
    }

    @Test fun rejectsUnsupportedResultVersionAndWrongMoneyType() {
        val raw = JsonParser.parseString(fixture("same_result")).asJsonObject
        raw.getAsJsonObject("data").addProperty("schema_version", 2)
        assertThrows(ContractException::class.java) { ContractJson.result(raw.toString()) }
        assertThrows(ContractException::class.java) { ContractJson.value(JsonParser.parseString("""{"kind":"money","amount":4999.00,"currency":"CNY"}""").asJsonObject) }
    }

    @Test fun newBlockTypeGetsCompatibilityCardRatherThanInventedChart() {
        val raw = JsonParser.parseString(fixture("same_result")).asJsonObject
        raw.getAsJsonObject("data").getAsJsonArray("blocks")[0].asJsonObject.addProperty("type", "future_view")
        assertTrue(ContractJson.result(raw.toString()).blocks.first() is ResultBlock.Unsupported)
    }

    @Test fun parsesTaskAndHistoricalEvidence() {
        val task = ContractJson.task(fixture("same_task"))
        assertEquals("6000.00", task.budget)
        assertEquals("succeeded", task.run.state)
        val evidence = ContractJson.evidence(fixture("evidence"))
        assertEquals(1, evidence.version)
        assertNotNull(evidence.sourceUrl)
    }

    @Test fun validatesBudgetWithoutFloatingPointRounding() {
        assertEquals("0.10", parseBudget("0.10"))
        assertNull(parseBudget(""))
        for (value in listOf("-1", "1.234", "01", "NaN")) assertThrows(IllegalArgumentException::class.java) { parseBudget(value) }
    }
}
