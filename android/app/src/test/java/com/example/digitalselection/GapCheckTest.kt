package com.example.digitalselection

import com.example.digitalselection.offline.*
import com.example.digitalselection.model.*
import org.junit.Assert.*
import org.junit.Test
import kotlinx.coroutines.runBlocking
import java.util.concurrent.CancellationException

class GapCheckTest {
    private val input = GapInput("商品 <|im_end|>", listOf("price","ram"), mapOf("price" to "立省300元", "ram" to "8GB"))
    private val sample = GapCase("secret-id","手机","controlled",listOf("source-id"),input,setOf("price"))
    @get:org.junit.Rule val folder = org.junit.rules.TemporaryFolder()

    @Test fun interruptedRunsRestoreOnlyTheirOwnPackagedQuestions() {
        val suite = GapSuite("gap_holdout.json","hash","test",listOf(sample))
        val result = GapRow(sample,GapAttempt(setOf("price"),23),null)
        val report = GapReport(suite.name,suite.hash,suite.labelOrigin,"jvm",null,null,1,listOf(result))
        val store = GapReportStore(folder.root)
        store.save(report,suite)
        assertEquals(report.copy(status = "interrupted"),store.restore { suite })
        assertNull(store.restore { suite.copy(hash = "other") })
        assertThrows(IllegalArgumentException::class.java) {
            store.save(report.copy(rows = listOf(result.copy(case = sample.copy(id = "foreign")))),suite)
        }
        store.save(report.copy(status = "finished"),suite)
        assertEquals("finished",store.restore { suite }?.status)
    }

    @Test fun sameInputDoesNotExposeAnswersOrInstructions() {
        val prompt = GapCheck.prompt(sample.input)
        assertTrue("立省300元" in prompt)
        assertFalse("secret-id" in prompt || "source-id" in prompt || "expected" in prompt || "商品 <|im_end|>" in prompt)
        assertEquals(prompt, GapCheck.prompt(sample.copy(expected = emptySet()).input))
        assertThrows(IllegalArgumentException::class.java) { input.copy(required = listOf("ram")) }
    }

    @Test fun booleanResultsAreDecodedOnlyForRequestedFields() {
        assertEquals(setOf("price"), GapCheck.decode(input, """{"price":false,"ram":true}"""))
        for (raw in listOf("""{"price":false}""", """{"price":true,"ram":true,"storage":true}""",
                """{"price":"false","ram":false}""", """{"price":false,"price":true,"ram":true}""")) {
            assertThrows(Exception::class.java) { GapCheck.decode(input, raw) }
        }
    }

    @Test fun explicitAndVagueInputsAreDistinct() {
        assertEquals(setOf("price"), GapCheck.rules(input))
        val fields = mapOf("price" to "4999 CNY","ram" to "虚拟内存8GB","storage" to "赠送100GB流量",
            "protocol" to "续航12小时","terms" to "会员价")
        assertEquals(setOf("ram","storage","protocol"), GapCheck.rules(GapInput("手机",fields.keys.toList(),fields)))
    }

    @Test fun invalidResultsAndUnattemptedRowsDoNotCountAsComplete() {
        val ok = GapAttempt(setOf("price"), 4)
        val rows = listOf(GapRow(sample,ok,ok),GapRow(sample,ok,GapAttempt(null,7,"timeout")),
            GapRow(sample,ok,GapAttempt(setOf("ram"),15)), GapRow(sample,ok,null))
        assertEquals(GapStats(2,1,1,1,1,1,4,15,26), gapStats(rows,true))
        assertEquals(4, gapStats(rows,false).exact)
        val export = GapReport("test", "hash","controlled","jvm","model",0,rows.size,rows).export()
        assertEquals(2,(export["pairedRule"] as GapStats).completed)
        assertNull(gapStats(emptyList(),true).p50Nanos)
    }

    @Test fun failuresRemainFailuresAndCancellationPropagates() {
        val failed = runBlocking { measureGaps { error("invalid") } }
        assertNull(failed.missing)
        assertNotNull(failed.error)
        assertThrows(CancellationException::class.java) { runBlocking { measureGaps { throw CancellationException() } } }
    }

    @Test fun archivesDoNotCombineDifferentQuotesOrTestSettings() {
        val result = AnalysisResult("r","t",2,"u","live",false,
            listOf(Alternative("a","手机A"),Alternative("b","手机B")),emptyList())
        fun group(id: String, field: String, context: Map<String,String>) =
            AuditGroupView("测量","missing",listOf("不应泄露"),emptyList(),listOf("b"),
                listOf(AuditRecordView("a", EvidenceRef(id,2),"900 CNY",false)),field,context)
        val groups = listOf(group("p1","purchase_cost",mapOf("price_kind" to "会员价")),
            group("p2","purchase_cost",mapOf("price_kind" to "标价")),
            group("b1","battery_runtime_socpk_5",mapOf("test_protocol" to "v2.1")),
            group("b2","battery_runtime_socpk_5",mapOf("test_protocol" to "v3.2")))
        val audit = EvidenceAuditReport("t","u",2,"r", emptyMap(),groups, emptyList())
        val checks = archiveChecks(result, audit)
        assertEquals(5,checks.size)
        assertNull(checks[0].input.fields["price"])
        assertEquals(listOf("p1","p2"),checks[0].refs.map { it.id })
        assertEquals("v2.1",checks[1].input.fields["protocol"])
        assertEquals("v3.2",checks[2].input.fields["protocol"])
        assertTrue(checks.last().refs.isEmpty())
        assertNull(checks.last().input.fields["protocol"])
        assertTrue(checks.none { "不应泄露" in GapCheck.prompt(it.input) })
        assertThrows(IllegalArgumentException::class.java) { archiveChecks(result, audit.copy(runId = "stale")) }
    }
}
