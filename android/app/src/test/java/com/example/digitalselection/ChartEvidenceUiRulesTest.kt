package com.example.digitalselection

import com.example.digitalselection.model.*
import com.example.digitalselection.ui.*
import org.junit.Assert.*
import org.junit.Test
import java.time.Instant

class ChartEvidenceUiRulesTest {
    private val ref=EvidenceRef("ev",1)
    private val phone=Alternative("slot","iPhone 17 Pro 256GB","pid","variant")
    private val result=AnalysisResult("r","t",2,"run","live",false,listOf(phone),emptyList(),setOf(ref))
    private val now=Instant.parse("2026-12-31T02:00:00Z")
    private val quote=PriceQuote("entry","6799.90".toBigDecimal(),"CNY","pid","doc","sku","shop",
        "CN","InStock",null,"single_offer",now.toString(),"fresh_snapshot",null,listOf(ref),
        configuration="12GB+256GB · 公开标价")

    @Test fun benchmarkDoesNotInventZeroForMalformedOrMissingDifference() {
        val pts=listOf(PurchasePoint("a","A",60.0,"60 min",ref),PurchasePoint("b","B",90.0,"90 min",ref))
        val chart=PurchaseDimension("d","测试",null,"30 min","min",pts,true,"battery","benchmark")
        assertEquals("记录相差 30 min",purchaseGapText(chart))
        for (bad in listOf("", "未提供", "30 g", "-2 min", "NaN min")) {
            assertEquals("记录差值待核对",purchaseGapText(chart.copy(gap=bad)))
        }
        assertEquals("记录相差 0 min",purchaseGapText(chart.copy(gap="0 min")))
        assertEquals("前两名并列",purchaseGapText(chart.copy(displayMode="verified",gap="0 min")))
    }

    @Test fun configurationCardsExposeExactCapacityAndCompleteMissingReason() {
        val row=MatrixRow("机身存储",emptyList(),"storage_gb")
        assertEquals("1 TB",configurationReading(row,Datum("slot",Value.Text("1024"),Basis(null,listOf(ref)))).first)
        val reason="销售配置与样机容量版本存在冲突，尚未取得能绑定准确配置的独立证据。"
        assertEquals("暂无数据" to reason,configurationReading(row,Datum("slot",Value.Missing(reason),Basis(null,emptyList()))))
        assertEquals("16 GB" to "iFixit 机型参考",
            configurationReading(MatrixRow("内存",emptyList(),"ram_gb"),Datum("slot",Value.Text("16"),Basis("ifixit_model_ram",listOf(ref)))))
    }

    @Test fun auditPaginationKeepsEveryGroupAndExactFilterWithoutScore() {
        val statuses=listOf("comparable","reference_only","missing","conflict")
        val groups=(0 until 23).map { i -> AuditGroupView("口径 $i",statuses[i%4],emptyList(),emptyList(),emptyList(),emptyList()) }
        val source=filterAuditGroups(groups,"all")
        assertEquals(groups,(0..4).flatMap { auditPage(source,it) })
        statuses.forEach { filter ->
            val matched=filterAuditGroups(groups,filter)
            assertEquals(groups.count { it.status==filter },matched.size)
            val pages=(0..(matched.size-1)/AUDIT_PAGE_SIZE).flatMap { auditPage(matched,it) }
            assertEquals(matched,pages)
        }
        assertTrue(filterAuditGroups(groups,"unrecognized").isEmpty())
        assertTrue(auditPage(emptyList<String>(),0).isEmpty())
        assertEquals(groups.take(5),auditPage(groups,-10))
        assertEquals(groups.takeLast(3),auditPage(groups,Int.MAX_VALUE))
    }

    @Test fun staleTaskRunRevisionOrResultCannotSupplyAuditOrPricePanel() {
        val audit=EvidenceAuditReport("t","run",2,"r",emptyMap(),emptyList(),emptyList())
        assertTrue(auditMatchesResult(audit,result))
        for (other in listOf(audit.copy(resultId="old"),audit.copy(runId="old"),audit.copy(taskId="other"),audit.copy(revision=1))) {
            assertFalse(auditMatchesResult(other,result))
        }
        val report=PriceReport("t","run",2,listOf(quote),emptyList())
        val state=AnalysisState(result=result,resultIsCurrent=true,prices=report)
        assertEquals(report,currentPricesFor(state))
        for (other in listOf(report.copy(runId="old"),report.copy(taskId="other"),report.copy(revision=1))) {
            assertNull(currentPricesFor(state.copy(prices=other)))
        }
        assertNull(currentPricesFor(state.copy(resultIsCurrent=false)))
        assertFalse(reportMatchesResult(result,"t","historic_run",2))
    }

    @Test fun budgetChartAcceptsOnlyCurrentCitedUniqueMatchingQuote() {
        assertEquals(listOf(quote to phone),budgetPlotRows(listOf(quote),result,now))
        val disallowed=listOf(
            quote.copy(refs=emptyList()),quote.copy(refs=listOf(ref.copy(version=2))),
            quote.copy(currency="USD"),quote.copy(selection="not_total_price"),
            quote.copy(freshness="stale_snapshot"),quote.copy(configuration="12GB+512GB · 公开标价")
        )
        disallowed.forEach { assertTrue("Unexpected plotted $it",budgetPlotRows(listOf(it),result,now).isEmpty()) }
        val ambiguous=result.copy(alternatives=listOf(phone,phone.copy(id="slot2",variantId="unknown")))
        assertTrue(budgetPlotRows(listOf(quote),ambiguous,now).isEmpty())
    }
}
