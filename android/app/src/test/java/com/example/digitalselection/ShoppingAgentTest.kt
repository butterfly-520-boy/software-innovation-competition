package com.example.digitalselection

import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import com.google.gson.JsonParser
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test

class ShoppingAgentTest {
    // A controlled response for wire validation only. Not a claim about a live product.
    private val raw = """
        {"meta":{"data_mode":"live"},"data":{
          "job_id":"job_one","task_id":"task_one","mode":"purchase","state":"needs_input",
          "base_result_id":"result_old","current_result_id":"result_two","expected_revision":3,
          "expected_run_id":"run_two","goal":"轻便，预算六千",
          "model":{"ready":false,"model":"controlled","provider":"test","inference_location":"local_pc"},
          "events":[],"usage":{"analysis_updates":1},"limits":{},"requests":[],"stop_reason":null,
          "shopping":{"result_id":"result_two","status":"insufficient","summary":"请核对价格",
            "tradeoff":"","follow_up":"缺少近期公开整件报价。",
            "intent":{"budget":"6000.00","min_storage_gb":256,"min_ram_gb":null,"max_weight_g":null,
              "priorities":["carry"],"excluded":["charging"],"clarifications":[],"interpretation":"rules"},
            "rows":[{"alternative_id":"alt","label":"样例A","state":"pending","reasons":["缺少报价"],
              "facts":[{"field":"carry","display":"200 g","evidence_refs":[{"evidence_id":"ev_a","version":2}]}]}],
            "gaps":[{"alternative_id":"alt","field":"price","action":"price","message":"样例A · 核实报价"}]
          }
        }}
    """.trimIndent()
    private val result = AnalysisResult("result_two", "task_one", 3, "run_two", "live", true,
        listOf(Alternative("alt","样例A")),
        listOf(ResultBlock.Metric("metric_a","重量","carry_weight","g","unknown","参考值",
            listOf(Datum("alt",Value.Number(200.0,"g"),Basis(null,listOf(EvidenceRef("ev_a",2))))))),
        setOf(EvidenceRef("ev_a",2)))

    @Test fun continuationSendsOnlyParentIdAndNewGoal() {
        val raw = AgentJson.startBody("result_two","再加500元",false,true,previousJobId="job_one")
        val body = JsonParser.parseString(raw).asJsonObject
        assertEquals("job_one",body["previous_job_id"].asString)
        assertFalse(body.has("jd_quotes")); assertFalse(body.has("previous_intent"))
        assertFalse(JsonParser.parseString(AgentJson.startBody("result_two","预算六千",false,true)).asJsonObject.has("previous_job_id"))
        assertTrue(runCatching { AgentJson.startBody("result_two","重算",true,false,previousJobId="job_one") }.isFailure)
    }

    @Test fun bindsDecisionToResultAndDeclaredReferences() {
        val job = AgentJson.job(raw)
        val decision = requireNotNull(job.decisionFor(result))
        assertEquals("6000.00",decision.intent.budget)
        assertEquals(listOf("charging"),decision.intent.excluded)
        assertEquals(listOf(EvidenceRef("ev_a",2)),decision.rows.single().facts.single().refs)
        assertEquals("price",decision.gaps.single().action)
        for (changed in listOf(result.copy(revision=2), result.copy(runId="run_three"), result.copy(id="result_old"),
            result.copy(taskId="task_other"), result.copy(mode="mock"), result.copy(declaredEvidence=emptySet()),
            result.copy(declaredEvidence=setOf(EvidenceRef("ev_a",1))), result.copy(alternatives=listOf(Alternative("alt","样例B"))))) {
            assertNull(job.decisionFor(changed))
        }
        for (status in listOf("failed","superseded","cancelled","running"))
            assertNull(job.copy(state=status).decisionFor(result))
    }

    @Test fun malformedOrStaleDecisionIsRejected() {
        for (bad in listOf(raw.replace("\"budget\":\"6000.00\"","\"budget\":6000.00"),
            raw.replace("\"version\":2","\"version\":0"),
            raw.replace("\"excluded\":[\"charging\"]","\"excluded\":[\"carry\"]"),
            raw.replace("\"action\":\"price\"","\"action\":\"unknown\""),
            raw.replace("\"current_result_id\":\"result_two\"","\"current_result_id\":\"different\""),
            raw.replace("\"expected_revision\":3","\"expected_revision\":null"),
            raw.replace("\"status\":\"insufficient\"","\"status\":\"recommend\""),
            raw.replace("\"mode\":\"purchase\"","\"mode\":\"audit\""))) {
            assertThrows(ContractException::class.java) { AgentJson.job(bad) }
        }
    }

    @Test fun professionalPreferenceAndContinuationRequireCurrentBoundEvidence() {
        val root=JsonParser.parseString(raw).asJsonObject
        val job=root.getAsJsonObject("data")
        job.addProperty("previous_job_id","parent_ok")
        val shopping=job.getAsJsonObject("shopping")
        shopping.getAsJsonObject("intent").add("priorities",JsonParser.parseString("[\"camera_readout\",\"display_density\"]"))
        shopping.getAsJsonArray("rows")[0].asJsonObject.getAsJsonArray("facts")[0].asJsonObject
            .addProperty("field","camera_readout")
        shopping.addProperty("explanation_source","model_selected")
        shopping.add("explanation_evidence_refs",JsonParser.parseString("[{\"evidence_id\":\"ev_a\",\"version\":2}]"))
        job.add("continuation",JsonParser.parseString("""{"previous_job_id":"parent_ok","previous_status":"no_match",
            "current_status":"insufficient","current_result_id":"result_two","clarification_pending":false,
            "changes":[{"field":"budget","before":"5500.00","after":"6000.00"}]}"""))
        val parsed=AgentJson.job(root.toString())
        assertEquals("5500.00",parsed.continuation!!.changes.single().before)
        assertEquals("camera_readout",requireNotNull(parsed.decisionFor(result)).rows.single().facts.single().field)
        val wrongCell=Datum("other",Value.Number(80.0,"g"),Basis(null,listOf(EvidenceRef("ev_a",2))))
        val wrongBlock=ResultBlock.Metric("b","重量","carry_weight","g","unknown","",listOf(wrongCell))
        val wrong=result.copy(blocks=listOf(wrongBlock))
        assertNull(parsed.decisionFor(wrong))
        val ref=shopping.getAsJsonArray("explanation_evidence_refs")[0].asJsonObject
        ref.addProperty("version",1)
        assertThrows(ContractException::class.java) { AgentJson.job(root.toString()) }
        ref.addProperty("version",2)
        job.getAsJsonObject("continuation").addProperty("current_result_id","other_result")
        assertThrows(ContractException::class.java) { AgentJson.job(root.toString()) }
    }

    @Test fun livePurchaseRequestCarriesOnlyBoundedGoalAndCurrentResult() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            server.enqueue(MockResponse().setBody(raw))
            val api = HttpShoppingApi(server.url("/").toString(),"guest_1234",live=true)
            val report = api.startPurchaseAgent("task_one","result_old","轻便，预算六千","idempotent_key")
            assertEquals("purchase", report.mode)
            val request = server.takeRequest()
            assertEquals("/v1/live/tasks/task_one/agents",request.path)
            assertEquals("POST",request.method)
            assertEquals("guest_1234",request.getHeader("X-Client-Session"))
            assertEquals("idempotent_key",request.getHeader("Idempotency-Key"))
            val data = JsonParser.parseString(request.body.readUtf8()).asJsonObject
            assertEquals(setOf("goal","mode","result_id","limits"), data.keySet())
            assertEquals("purchase",data["mode"].asString)
            assertEquals("result_old",data["result_id"].asString)
            assertFalse(JsonParser.parseString(AgentJson.startBody("r","audit",false)).asJsonObject.has("mode"))
        }
    }

    @Test fun supplementaryLinkAppendsAsEvidenceWithoutCatalogFlag() {
        val incoming = requireNotNull(IncomingShare.parse("相关测评 https://example.org/review"))
        val data = JsonParser.parseString(ContractJson.sharedInputs(incoming)).asJsonObject
        val item = data["inputs"].asJsonArray.single().asJsonObject
        assertEquals("link",item["kind"].asString)
        assertEquals("https://example.org/review",item["payload"].asJsonObject["url"].asString)
        assertFalse(data.has("add_to_comparison"))
    }
}
