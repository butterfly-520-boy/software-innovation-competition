package com.example.digitalselection

import com.example.digitalselection.data.*
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test

class EvidenceAuditParserTest {
    private fun raw()=javaClass.classLoader!!.getResource("contracts/actual-evidence-audit.json")!!.readText()
    @Test fun realAuditPreservesGroupsReasonsAndEvidenceLinks() {
        val audit=ContractJson.audit(raw())
        assertTrue(audit.groups.isNotEmpty())
        assertTrue(audit.groups.all { it.status in listOf("comparable","reference_only","conflict","missing") && it.reasons.isNotEmpty() })
        assertTrue(audit.groups.flatMap { it.records }.all { it.ref.id.isNotBlank() && it.ref.version>0 })
        assertEquals(audit.groups.size,audit.counts.values.sum())
    }
    @Test fun requestPinsTaskAndResultAndCarriesGuest()=runBlocking {
        MockWebServer().use { server ->
            server.start();server.enqueue(MockResponse().setBody(raw()))
            val api=HttpShoppingApi(server.url("/").toString(),"android_audit_test_guest",live=true)
            api.audit("task_test","result_test")
            val req=server.takeRequest();assertEquals("/v1/live/tasks/task_test/results/result_test/audit",req.path)
            assertEquals("android_audit_test_guest",req.getHeader("X-Client-Session"))
        }
    }
}
