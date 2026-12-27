package com.example.digitalselection

import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import com.example.digitalselection.ui.AnalysisCoordinator
import kotlinx.coroutines.*
import kotlinx.coroutines.test.*
import org.junit.Assert.*
import org.junit.Test

private open class FakeApi : ShoppingApi {
    val initial = ContractJson.task(fixture("same_task"))
    val originalResult = ContractJson.result(fixture("same_result"))
    var createCount = 0
    override suspend fun checkConnection() = "mock"
    override suspend fun create(query: String, budget: String?, scenario: String, key: String): Task { createCount++; return initial }
    override suspend fun updateBudget(task: Task, query: String, budget: String?, key: String) = initial
    override suspend fun confirm(task: Task, product: Product, key: String) = initial
    override suspend fun task(id: String) = initial
    override suspend fun run(id: String) = initial.run
    override suspend fun result(taskId: String, resultId: String) = originalResult
    override suspend fun product(id: String) = Product(id, "模拟商品", "variant_$id")
    override suspend fun evidence(taskId: String, ref: EvidenceRef) = ContractJson.evidence(fixture("evidence"))
}

@OptIn(ExperimentalCoroutinesApi::class)
class AnalysisCoordinatorTest {
    @Test fun evidenceMustMatchBothIdAndVersion() = runTest {
        val api = FakeApi()
        val c = AnalysisCoordinator(api, this)
        val evidence = ContractJson.evidence(fixture("evidence"))
        c.analyze("旅行", "6000", DemoScenario.SAME)
        advanceUntilIdle()
        for (wrong in listOf(EvidenceRef(evidence.id, evidence.version+1),EvidenceRef("other", evidence.version))) {
            c.openEvidence(wrong)
            advanceUntilIdle()
            assertNull(c.state.value.evidence)
            assertNotNull(c.state.value.evidenceError)
        }
        c.openEvidence(EvidenceRef(evidence.id,evidence.version))
        advanceUntilIdle()
        assertEquals(evidence,c.state.value.evidence)
    }

    @Test fun publishesOnlyResultWithMatchingTaskAndRun() = runTest {
        val api = FakeApi(); val c = AnalysisCoordinator(api, this)
        c.analyze("旅行", "6000", DemoScenario.SAME)
        advanceUntilIdle()
        assertTrue(c.state.value.resultIsCurrent)
        assertEquals(api.originalResult.id, c.state.value.result?.id)
        assertEquals("6000.00", c.state.value.resultBudget)
    }

    @Test fun rejectsResultForAnotherRevision() = runTest {
        val api = object : FakeApi() {
            override suspend fun result(taskId: String, resultId: String) = originalResult.copy(revision = initial.revision + 1)
        }
        val c = AnalysisCoordinator(api, this)
        c.analyze("旅行", "6000", DemoScenario.SAME); advanceUntilIdle()
        assertNull(c.state.value.result)
        assertFalse(c.state.value.busy)
        assertNotNull(c.state.value.error)
    }

    @Test fun lateUncancellableOldRequestCannotOverwriteNewTask() = runTest {
        val api = object : FakeApi() {
            override suspend fun create(query: String, budget: String?, scenario: String, key: String): Task {
                createCount++
                if (query == "old") withContext(NonCancellable) { delay(1000) }
                return initial.copy(id = if (query == "old") "task_old" else "task_new", run = initial.run.copy(taskId = if (query == "old") "task_old" else "task_new"))
            }
            override suspend fun result(taskId: String, resultId: String) = originalResult.copy(taskId = taskId)
        }
        val c = AnalysisCoordinator(api, this)
        c.analyze("old", "6000", DemoScenario.SAME); runCurrent()
        c.analyze("new", "6000", DemoScenario.SAME); advanceUntilIdle()
        assertEquals("task_new", c.state.value.task?.id)
        assertEquals("task_new", c.state.value.result?.taskId)
    }

    @Test fun invalidBudgetDoesNotSendRequest() = runTest {
        val api = FakeApi(); val c = AnalysisCoordinator(api, this)
        c.analyze("旅行", "1.234", DemoScenario.SAME); advanceUntilIdle()
        assertEquals(0, api.createCount)
        assertNotNull(c.state.value.error)
    }

    @Test fun showsConfirmationAndCanContinueWithSelectedProduct() = runTest {
        val api = object : FakeApi() {
            override suspend fun create(query: String, budget: String?, scenario: String, key: String) = initial.copy(run = initial.run.copy(state = "needs_confirmation", confirmations = listOf(Confirmation("选择商品", listOf("phone_a")))))
        }
        val c = AnalysisCoordinator(api, this)
        c.analyze("旅行", "6000", DemoScenario.CONFIRM); advanceUntilIdle()
        assertEquals(1, c.state.value.choices.size)
        assertNull(c.state.value.result)
        c.confirm(c.state.value.choices.first()); advanceUntilIdle()
        assertNotNull(c.state.value.result)
        assertTrue(c.state.value.choices.isEmpty())
    }

    @Test fun pollingCanBeStoppedWithoutClaimingServerTaskWasCancelled() = runTest {
        val api = object : FakeApi() {
            override suspend fun create(query: String, budget: String?, scenario: String, key: String) = initial.copy(run = initial.run.copy(state = "running"))
            override suspend fun run(id: String) = initial.run.copy(state = "running")
        }
        val c = AnalysisCoordinator(api, this)
        c.analyze("旅行", "6000", DemoScenario.SAME); runCurrent()
        c.stopWaiting(); advanceUntilIdle()
        assertFalse(c.state.value.busy)
        assertTrue(c.state.value.error.orEmpty().contains("服务端任务可能继续"))
    }
}
