package com.example.digitalselection

import com.example.digitalselection.data.ContractJson
import com.example.digitalselection.model.ResultBlock
import com.example.digitalselection.model.Value
import org.junit.Assert.*
import org.junit.Test

/** Captured actual HTTP responses, not hand-created product facts. */
class AssociatedComparisonParserTest {
    private fun read(name: String) = javaClass.classLoader!!.getResource("contracts/$name.json")!!.readText()
    @Test fun realAssociatedResultKeepsBothObjectsMatrixAndTraceableNumbers() {
        val result = ContractJson.result(read("associated-real-result"))
        assertEquals("live", result.mode)
        assertEquals(2, result.alternatives.size)
        val identity = result.blocks.filterIsInstance<ResultBlock.Matrix>().single()
        assertTrue(identity.rows.any { it.label == "规范型号" && it.cells.size == 2 })
        val weight = result.blocks.filterIsInstance<ResultBlock.Metric>().single { it.metricId == "carry_weight" }
        assertEquals("comparable", weight.comparable)
        assertTrue(weight.data.all { it.value is Value.Number && it.basis.refs.isNotEmpty() })
        assertTrue(result.blocks.filterIsInstance<ResultBlock.Curve>().isEmpty())
    }
    @Test fun realTaskDistinguishesDiscoveredReferencesFromUserProducts() {
        val task = ContractJson.task(read("associated-real-task"))
        assertEquals(4, task.sources.size)
        assertEquals(2, task.sources.count { it.origin == "official_discovery" })
    }
}
