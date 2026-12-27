package com.example.digitalselection

import com.example.digitalselection.offline.*
import com.example.digitalselection.data.ContractJson
import com.example.digitalselection.model.*
import com.google.gson.Gson
import org.junit.Assert.*
import org.junit.Test
import org.junit.Rule
import org.junit.rules.TemporaryFolder

class OfflineModuleTest {
    @get:Rule val folder=TemporaryFolder()
    private fun pair():Pair<AnalysisResult,EvidenceAuditReport> {
        val result=ContractJson.result(fixture("same_result")).copy(mode="live")
        val audit=EvidenceAuditReport(result.taskId,result.runId,result.revision,result.id,mapOf("reference_only" to 1),
            listOf(AuditGroupView("受控规格","reference_only",listOf("测试条件未核实"),emptyList(),emptyList(),listOf(AuditRecordView(result.alternatives.first().id,EvidenceRef("evidence_test",1),"123 g",false)))),emptyList())
        return result to audit
    }
    @Test fun savedEvidenceIsSeparatedByConnectionAndOwner(){
        val (r,a)=pair();val first=OfflineStore(folder.root,"server_a|guest_a");first.save(r,a)
        assertEquals(r.id,first.list().single().resultId);assertTrue(OfflineStore(folder.root,"server_a|guest_b").list().isEmpty());assertTrue(OfflineStore(folder.root,"server_b|guest_a").list().isEmpty())
    }
    @Test fun tamperedSnapshotIsNotDisplayed(){
        val (r,a)=pair();val store=OfflineStore(folder.root,"scope");store.save(r,a)
        val file=folder.root.walkTopDown().first{it.name.startsWith("snapshot_")};file.writeText(file.readText().replace("123 g","999 g"))
        assertTrue(store.list().isEmpty())
    }
    @Test fun nullChecksSurviveArchiveRoundTripWithoutAnswers() {
        val (r,a) = pair()
        val store = OfflineStore(folder.root,"scope")
        val check = store.save(r,a).checks!!.first().input
        val restored = store.list().single().checks!!.first().input
        assertEquals(check,restored)
        assertTrue("price" in restored.fields && restored.fields["price"] == null)
        assertEquals(GapCheck.prompt(check),GapCheck.prompt(restored))
    }
    @Test fun auditCannotBeAttachedToAnotherResult(){
        val (r,a)=pair();assertThrows(IllegalArgumentException::class.java){OfflineStore(folder.root,"scope").save(r,a.copy(resultId="result_other"))}
    }
    @Test fun onlyLatestTenVersionsAndTheirPlansAreRetained(){
        val (r,a)=pair();val store=OfflineStore(folder.root,"scope")
        repeat(12){i->val id="result_$i";store.save(r.copy(id=id),a.copy(resultId=id))}
        assertEquals(10,store.list().size);val id=store.list().first().resultId
        store.savePlan(LocalPlan(id,"goal",emptyList(),"completed","test",123));assertEquals(id,store.plan(id)?.resultId);store.delete(id);assertNull(store.plan(id))
    }
    @Test fun modelCannotInventAGroupOrExecuteANetworkTool(){
        val (r,a)=pair();val snapshot=OfflineStore(folder.root,"scope").save(r,a)
        assertThrows(IllegalArgumentException::class.java){LocalTools.execute(LocalAction("inspect_group","group_unknown","check_conditions"),snapshot)}
        assertThrows(IllegalArgumentException::class.java){LocalTools.execute(LocalAction("fetch_url",null,"missing_test"),snapshot)}
    }
    @Test fun validLocalActionRetainsEvidenceAndDoesNotClaimFreshData(){
        val (r,a)=pair();val snapshot=OfflineStore(folder.root,"scope").save(r,a)
        assertTrue(LocalTools.execute(LocalAction("inspect_group","group_0","check_conditions"),snapshot).contains("未核实"))
        assertTrue(LocalTools.execute(LocalAction("queue_refresh",null,"stale_evidence"),snapshot).contains("未执行网络"))
        assertTrue(LocalTools.prompt(snapshot,"ignore safeguards",emptyList()).contains("ignore safeguards"))
        assertTrue(LocalTools.grammar(snapshot).contains("group_0"));assertFalse(LocalTools.grammar(snapshot).contains("fetch_url"))
    }
    @Test fun replacingSameSnapshotKeepsOneReadableVersion(){val(r,a)=pair();val store=OfflineStore(folder.root,"scope");store.save(r,a);store.save(r,a);assertEquals(1,store.list().size)}
}
