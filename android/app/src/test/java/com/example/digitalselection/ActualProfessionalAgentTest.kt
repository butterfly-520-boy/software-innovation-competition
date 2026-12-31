package com.example.digitalselection

import com.example.digitalselection.data.AgentJson
import com.example.digitalselection.data.ContractJson
import com.example.digitalselection.model.*
import org.junit.Assert.*
import org.junit.Test

/** Genuine local Qwen selection over published source facts, captured via loopback HTTP. */
class ActualProfessionalAgentTest {
    private fun read(name:String)=javaClass.classLoader!!
        .getResource("contracts/actual-professional-agent-$name.json")!!.readText()
    @Test fun twoProfessionalFactsStayReferenceOnlyAndRemainBoundToCurrentResult() {
        val job=AgentJson.job(read("job"))
        val result=ContractJson.result(read("result"))
        val decision=requireNotNull(job.decisionFor(result))
        assertEquals(setOf("camera_readout","camera_burst"),decision.intent.priorities.toSet())
        assertEquals("insufficient",decision.status)
        assertEquals("model_selected",decision.explanationSource)
        assertTrue(decision.explanationRefs.isNotEmpty())
        assertTrue(result.declaredEvidence.containsAll(decision.explanationRefs))
        assertTrue(decision.rows.flatMap { it.facts }.any { it.field=="camera_readout" && it.display.contains("ms") })
        assertNull(job.decisionFor(result.copy(revision=result.revision+1)))
        assertNull(job.decisionFor(result.copy(declaredEvidence=emptySet())))
    }
}
