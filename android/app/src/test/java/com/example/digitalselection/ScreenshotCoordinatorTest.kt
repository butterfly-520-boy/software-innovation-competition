package com.example.digitalselection

import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import com.example.digitalselection.ui.AnalysisCoordinator
import kotlinx.coroutines.*
import kotlinx.coroutines.test.*
import java.io.IOException
import org.junit.Assert.*
import org.junit.Test

private open class ScreenshotFlowApi : ShoppingApi {
    var current=ContractJson.task(fixture("same_task"))
    val baseResult=ContractJson.result(fixture("same_result"))
    val scan=ScreenshotJson.report(ScreenshotCoordinatorTest::class.java.classLoader!!.getResource("contracts/ocr-report.json")!!.readText())
    var attached=0;var reviewed=0
    override suspend fun checkConnection()="mock"
    override suspend fun create(query: String,budget: String?,scenario: String,key: String)=current
    override suspend fun updateBudget(task: Task,query: String,budget: String?,key: String)=current
    override suspend fun confirm(task: Task,product: Product,key: String)=current
    override suspend fun task(id: String)=current
    override suspend fun run(id: String)=current.run
    override suspend fun result(taskId: String,resultId: String)=baseResult.copy(taskId=taskId,revision=current.revision,runId=current.run.id)
    override suspend fun product(id: String)=Product(id,id,null)
    override suspend fun evidence(taskId: String,ref: EvidenceRef)=ContractJson.evidence(fixture("evidence"))
    override suspend fun uploadScreenshot(bytes: ByteArray,mime: String)=scan.assetId
    override suspend fun screenshot(assetId: String,taskId: String?,extract: Boolean)=scan
    override suspend fun screenshotPreview(assetId: String)="preview".toByteArray()
    override suspend fun attachScreenshot(task: Task?,assetId: String,ocrRevision: Int,key: String): Task {
        attached++;current=current.copy(revision=current.revision+1,run=current.run.copy(revision=current.revision+1,id="run_pending",state="needs_confirmation",confirmations=emptyList(),resultId=null))
        return current
    }
    override suspend fun confirmScreenshot(task: Task,report: ScreenshotReport,review: ScreenshotReview,key: String): Task {
        reviewed++;current=current.copy(revision=current.revision+1,run=current.run.copy(revision=current.revision+1,id="run_reviewed",state="succeeded",resultId=baseResult.id))
        return current
    }
}

@OptIn(ExperimentalCoroutinesApi::class)
class ScreenshotCoordinatorTest {
    @Test fun uploadWaitsForReviewAndConfirmCreatesNewAnalysisVersion()=runTest {
        val api=ScreenshotFlowApi();val c=AnalysisCoordinator(api,this)
        c.analyze("initial","",DemoScenario.SAME);advanceUntilIdle();val before=c.state.value.task!!.revision
        c.importScreenshot(byteArrayOf(1),"image/png");advanceUntilIdle()
        assertTrue(c.state.value.screenshotDialog);assertFalse(c.state.value.screenshotBusy)
        assertFalse(c.state.value.resultIsCurrent);assertEquals("needs_confirmation",c.state.value.run?.state)
        assertEquals(0,api.reviewed);assertEquals(1,api.attached)
        c.confirmScreenshot(ScreenshotReview(api.scan.suggestedModel,"6999.00","CNY","listed",api.scan.candidates.first().lineId,"",null));advanceUntilIdle()
        assertFalse(c.state.value.screenshotDialog);assertTrue(c.state.value.resultIsCurrent)
        assertEquals(before+2,c.state.value.task!!.revision);assertEquals(3,c.state.value.preferredResultTab)
    }
    @Test fun inferenceFailurePreservesPriorResultAndDoesNotAttachUnconfirmedInput()=runTest {
        val api=object: ScreenshotFlowApi() { override suspend fun screenshot(assetId: String,taskId: String?,extract: Boolean): ScreenshotReport { throw IOException("test offline OCR failure") } }
        val c=AnalysisCoordinator(api,this);c.analyze("initial","",DemoScenario.SAME);advanceUntilIdle();val result=c.state.value.result
        c.importScreenshot(byteArrayOf(1),"image/png");advanceUntilIdle()
        assertEquals(result,c.state.value.result);assertTrue(c.state.value.resultIsCurrent)
        assertNotNull(c.state.value.screenshotError);assertEquals(0,api.attached)
    }
    @Test fun cancellingWaitDoesNotPublishALateOcrReply()=runTest {
        val api=object: ScreenshotFlowApi() { override suspend fun screenshot(assetId: String,taskId: String?,extract: Boolean): ScreenshotReport { delay(1000);return scan } }
        val c=AnalysisCoordinator(api,this);c.analyze("initial","",DemoScenario.SAME);advanceUntilIdle()
        c.importScreenshot(byteArrayOf(1),"image/png");runCurrent();assertTrue(c.state.value.screenshotBusy)
        c.closeScreenshot();advanceUntilIdle()
        assertFalse(c.state.value.screenshotDialog);assertFalse(c.state.value.screenshotBusy);assertEquals(0,api.attached)
    }
}
