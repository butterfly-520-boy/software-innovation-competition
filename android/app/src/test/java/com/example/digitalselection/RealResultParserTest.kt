package com.example.digitalselection

import com.example.digitalselection.data.ContractJson
import com.example.digitalselection.model.ResultBlock
import org.junit.Assert.*
import org.junit.Test

class RealResultParserTest {
    @Test fun actualPythonRealSourceResponseParsesWithoutMockFacts() {
        val text = javaClass.classLoader!!.getResource("contracts/live-result.json")!!.readText()
        val result = ContractJson.result(text)
        assertEquals("live", result.mode)
        assertTrue(result.partial)
        assertEquals(2, result.alternatives.size)
        assertTrue(result.blocks.none { it is ResultBlock.Curve })
        assertTrue(result.blocks.filterIsInstance<ResultBlock.Metric>().none { it.unit == "CNY" })
        assertEquals(6, result.blocks.filterIsInstance<ResultBlock.Summary>().flatMap { it.refs }.distinct().size)
    }
}
