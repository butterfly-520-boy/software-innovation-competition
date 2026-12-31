package com.example.digitalselection

import com.example.digitalselection.data.AgentJson
import com.example.digitalselection.data.ContractJson
import com.example.digitalselection.model.ShoppingIntent
import com.example.digitalselection.ui.*
import org.junit.Assert.*
import org.junit.Test

class AgentPresentationTest {
    @Test fun fullGoalUsesConfirmedAmountsUnitsAndPreferenceOrderNotRelativeText() {
        val intent=ShoppingIntent("2500.00",256,12,200,listOf("battery","camera_readout"),
            listOf("carry"),emptyList(),"rules")
        assertEquals("预算不超过2500.00元，至少256GB存储，运存至少12GB，重量不超过200克，优先续航，其次4K25p 滚动读出时间，不考虑轻便",
            intent.fullGoal())
    }
    @Test fun relativeLastGoalAndOtherTaskDoNotBecomeNewConfirmedGoal() {
        val cl=javaClass.classLoader!!
        val result=ContractJson.result(cl.getResource("contracts/actual-professional-agent-result.json")!!.readText())
        val job=AgentJson.job(cl.getResource("contracts/actual-professional-agent-job.json")!!.readText())
            .copy(goal="再加500元",previousJobId="parent_example")
        val reconstructed=requireNotNull(job.confirmedGoalFor(result))
        assertFalse(reconstructed.contains("再加500"))
        assertTrue(reconstructed.contains("滚动读出"))
        assertNull(job.confirmedGoalFor(result.copy(taskId="other_task")))
        assertNull(job.copy(state="failed").confirmedGoalFor(result))
    }
    @Test fun submittingIsDisabledDuringUncertainRestoreOrStop() {
        assertFalse(AgentState(loading=true).canSubmit())
        assertFalse(AgentState(stopping=true).canSubmit())
        assertFalse(AgentState(recoveryRequired=true).canSubmit())
        assertTrue(AgentState().canSubmit())
    }
}
