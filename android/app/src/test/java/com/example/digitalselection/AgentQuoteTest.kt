package com.example.digitalselection

import com.example.digitalselection.data.AgentJson
import com.example.digitalselection.data.ContractException
import com.example.digitalselection.data.parseShopping
import com.example.digitalselection.model.*
import com.example.digitalselection.ui.agentQuoteOptions
import com.google.gson.JsonParser
import java.time.Instant
import org.junit.Assert.*
import org.junit.Test

class AgentQuoteTest {
    private val now = Instant.parse("2026-12-29T16:30:00Z")
    private val phone = Alternative("alt", "iPhone 17 Pro 256GB", "phone", "sku_a")
    private val result = AnalysisResult("r", "t", 1, "run", "live", false, listOf(phone), emptyList())
    private val price = JdObservedPrice("7498.80".toBigDecimal(), "Apple iPhone 17 Pro 256GB 深蓝色", now.toString(), "补贴后价")
    private val quote = AgentQuote(phone.id, phone.productId, phone.variantId, "7498.80", "补贴后价", now.toString(),256,null)
    private fun selected(observation: JdObservedPrice = price, snapshot: AnalysisResult = result) =
        snapshot.agentQuoteOptions(mapOf(phone.id to observation), now)

    @Test fun onlyFreshMatchingExactOptionsAreOffered() {
        assertEquals(listOf(quote),selected())
        assertEquals(1, selected(price.copy(observedAt=now.minusSeconds(300).toString())).size)
        assertTrue(selected(price.copy(observedAt=now.minusSeconds(300).minusMillis(1).toString())).isEmpty())
        assertTrue(selected(price.copy(observedAt=now.plusMillis(1).toString())).isEmpty())
        assertTrue(selected(snapshot=result.copy(mode="mock")).isEmpty())
        assertTrue(selected(price.copy(label="分期")).isEmpty())
        assertTrue(selected(price.copy(amount="123.456".toBigDecimal())).isEmpty())
        for (title in listOf("iPhone 17 Pro 512GB", "iPhone 17 Pro Max 256GB",
            "iPhone 17 Pro", "iPhone 17 Pro 256/512GB", "iPhone 17 Pro 256GB 手机壳")) {
            assertTrue(title, selected(price.copy(title=title)).isEmpty())
        }
    }

    @Test fun onlyConfirmedMinimalRecordsGoIntoOneRequest() {
        fun body(quotes:List<AgentQuote>) = JsonParser.parseString(
            AgentJson.startBody(result.id,"预算八千",false,true,quotes)
        ).asJsonObject
        assertFalse(body(emptyList()).has("jd_quotes"))
        val payload = body(selected())
        val item = payload["jd_quotes"].asJsonArray.single().asJsonObject
        assertEquals(setOf("alternative_id","product_id","variant_id","amount","kind","observed_at",
            "storage_gb","ram_gb","confirmed"), item.keySet())
        assertTrue(item["amount"].asJsonPrimitive.isString)
        assertEquals("7498.80",item["amount"].asString)
        assertTrue(item["confirmed"].asBoolean)
        assertTrue(item["ram_gb"].isJsonNull)
        assertFalse(payload.toString().contains("深蓝色"))
        assertFalse(body(emptyList()).has("jd_quotes"))
        assertThrows(IllegalArgumentException::class.java) { body(listOf(quote,quote)) }
        assertThrows(IllegalArgumentException::class.java) {
            AgentJson.startBody(result.id,"核对",false,false,listOf(quote))
        }
    }

    private val raw = """
        {"result_id":"r","status":"insufficient","summary":"需要核对","tradeoff":"","follow_up":"",
         "intent":{"budget":"8000.00","priorities":["cpu_efficiency","gpu_efficiency"],"excluded":[],
            "clarifications":[],"interpretation":"rules"},
         "rows":[{"alternative_id":"alt","label":"iPhone 17 Pro 256GB","state":"pending","reasons":[],"facts":[],
             "jd_quote":{"alternative_id":"alt","product_id":"phone","variant_id":"sku_a",
             "amount":"7498.80","kind":"补贴后价","observed_at":"2026-12-29T16:30:00Z","storage_gb":256,
             "ram_gb":null,"confirmed":true,"status":"conditional","note":"核实资格"}}],
         "gaps":[{"alternative_id":"alt","field":"gpu_efficiency","action":"official","message":"补充芯片依据"}]}
    """.trimIndent()

    private fun parse(s:String) = parseShopping(JsonParser.parseString(s).asJsonObject, result.id)

    @Test fun deviceObservationDoesNotNeedAHiddenServerReferenceAndCannotMoveBetweenProducts() {
        val decision = parse(raw)
        assertEquals(quote,decision.rows.single().jdQuote!!.quote)
        assertEquals("conditional",decision.rows.single().jdQuote!!.status)
        assertTrue(decision.rows.single().facts.isEmpty())
        assertEquals(listOf("cpu_efficiency","gpu_efficiency"),decision.intent.priorities)
        val job = AgentJob("job",result.taskId,"needs_input",result.id,result.id,"预算八千",
            AgentModelInfo(false,"ollama","local","local_pc"),emptyMap(),emptyMap(),emptyList(),emptyList(),null,
            "purchase",result.revision,result.runId,decision)
        assertEquals(decision,job.decisionFor(result))
        assertNull(job.decisionFor(result.copy(alternatives=listOf(phone.copy(variantId="sku_b")))))
        assertNull(job.decisionFor(result.copy(alternatives=listOf(phone.copy(productId="phone_b")))))
    }

    @Test fun malformedQuoteAndUnconfirmedDevicePriceAreRejected() {
        for (s in listOf(raw.replace("\"7498.80\"", "7498.80"),raw.replace("true","false"),
            raw.replace("true","1"),raw.replace("conditional","paid"),raw.replace("补贴后价","月付"),
            raw.replace("storage_gb\":256","storage_gb\":32"))) {
            assertThrows(ContractException::class.java) { parse(s) }
        }
    }
}
