package com.example.digitalselection

import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import com.example.digitalselection.ui.AgentCoordinator
import kotlinx.coroutines.*
import kotlinx.coroutines.test.*
import org.junit.Assert.*
import org.junit.Test

private open class AgentApi:ShoppingApi {
    val initial=ContractJson.task(fixture("same_task"))
    val result=ContractJson.result(fixture("same_result"))
    val model=AgentModelInfo(true,"ollama","test-local","local_pc")
    var current=AgentJob("agent_test",result.taskId,"queued",result.id,result.id,"test",model,emptyMap(),mapOf("model_calls" to 3),emptyList(),emptyList(),null)
    override suspend fun agentModel()=model
    override suspend fun startAgent(taskId:String,resultId:String,goal:String,quick:Boolean,key:String)=current
    override suspend fun agent(taskId:String,jobId:String?):AgentJob=if(jobId==null)throw ApiException(404,"AGENT_NOT_FOUND","none") else current.copy(state="completed",resultId="result_updated").also {current=it}
    override suspend fun cancelAgent(taskId:String,jobId:String)=current.copy(state="cancelled").also {current=it}
    override suspend fun checkConnection()="live"
    override suspend fun create(query:String,budget:String?,scenario:String,key:String)=initial
    override suspend fun updateBudget(task:Task,query:String,budget:String?,key:String)=initial
    override suspend fun confirm(task:Task,product:Product,key:String)=initial
    override suspend fun task(id:String)=initial
    override suspend fun run(id:String)=initial.run
    override suspend fun result(taskId:String,resultId:String)=result
    override suspend fun product(id:String)=Product(id,"test",null)
    override suspend fun evidence(taskId:String,ref:EvidenceRef)=throw UnsupportedOperationException()
}

@OptIn(ExperimentalCoroutinesApi::class)
class AgentModuleTest {
    @Test fun purchaseModeCanRunAfterModelProbeFailsAndReconnectToTheSameJob()=runTest {
        val api=object:AgentApi() {
            var sent: String? = null
            override suspend fun agentModel():AgentModelInfo = throw ApiException(503,"OFFLINE","unreachable")
            override suspend fun agent(taskId:String,jobId:String?): AgentJob {
                if(sent == null) throw ApiException(404,"NOT_FOUND","none")
                if(jobId != null) current = current.copy(state="completed", resultId="result_next")
                return current
            }
            override suspend fun startPurchaseAgent(taskId:String,resultId:String,goal:String,key:String): AgentJob {
                sent = goal
                current = current.copy(mode="purchase",goal=goal)
                return current
            }
        }
        val receipts=mutableListOf<String>()
        val controller=AgentCoordinator(api,this){_,resultId->receipts+=resultId}
        controller.attach(api.result.taskId)
        advanceUntilIdle()
        controller.start(api.result,"预算六千",false,purchase=true)
        assertNull(api.sent) // Mock analysis cannot be sent to the purchase endpoint.
        controller.start(api.result.copy(mode="live"),"  预算六千  ",false,purchase=true)
        runCurrent()
        assertEquals("预算六千",api.sent)
        assertEquals("purchase", controller.state.value.job?.mode)
        controller.reconnect()
        advanceUntilIdle()
        assertEquals("completed",controller.state.value.job?.state)
        assertEquals(listOf("result_next"),receipts)
    }

    @Test fun rejectsJobFromAnotherModeBeforePolling()=runTest {
        val api=object:AgentApi() {
            override suspend fun startPurchaseAgent(taskId:String,resultId:String,goal:String,key:String)=current
        }
        val controller=AgentCoordinator(api,this){_,_->fail("unexpected adoption")}
        controller.attach(api.result.taskId)
        advanceUntilIdle()
        controller.start(api.result.copy(mode="live"),"想买轻一些的手机",false,purchase=true)
        advanceUntilIdle()
        assertNull(controller.state.value.job)
        assertTrue(controller.state.value.error.orEmpty().contains("模式"))
    }

    @Test fun cancellationAfterAcceptedRefreshStillNotifiesAnalysis()=runTest {
        val api=object:AgentApi() {
            override suspend fun cancelAgent(taskId:String,jobId:String)=
                current.copy(state="cancelled",usage=mapOf("analysis_updates" to 1),expectedRunId="run_new")
        }
        val receipts=mutableListOf<String>()
        val controller=AgentCoordinator(api,this){_,resultId->receipts+=resultId}
        controller.attach(api.result.taskId)
        runCurrent()
        controller.start(api.result,"review",false)
        runCurrent()
        controller.cancel()
        advanceUntilIdle()
        assertEquals(listOf(api.result.id),receipts)
        assertEquals("cancelled",controller.state.value.job?.state)
    }

    @Test fun pollingAdoptsNewResultAndKeepsExecutionRecord()=runTest {
        val api=AgentApi();val adopted=mutableListOf<String>();val c=AgentCoordinator(api,this){_,r->adopted+=r}
        c.attach(api.result.taskId);advanceUntilIdle();c.start(api.result,"test",true);advanceUntilIdle()
        assertEquals("completed",c.state.value.job?.state);assertEquals(listOf("result_updated"),adopted)
    }
    @Test fun cancellationStopsPollingAndRetainsServerStatus()=runTest {
        val api=object:AgentApi(){override suspend fun agent(taskId:String,jobId:String?)=if(jobId==null)throw ApiException(404,"NOT_FOUND","none") else current}
        val c=AgentCoordinator(api,this){_,_->};c.attach(api.result.taskId);runCurrent();c.start(api.result,"test",false);runCurrent();c.cancel();runCurrent()
        assertEquals("cancelled",c.state.value.job?.state);assertFalse(c.state.value.loading)
    }
    @Test fun taskSwitchRejectsLateUncancellableResponse()=runTest {
        val api=object:AgentApi(){override suspend fun agent(taskId:String,jobId:String?):AgentJob {withContext(NonCancellable){delay(1000)};return current}}
        val c=AgentCoordinator(api,this){_,_->};c.attach(api.result.taskId);runCurrent();c.attach(null);advanceUntilIdle()
        assertNull(c.state.value.job);assertNull(c.state.value.error)
    }
    @Test fun wrongTaskJobIsRejected()=runTest {
        val api=object:AgentApi(){override suspend fun agent(taskId:String,jobId:String?)=current.copy(taskId="task_other")}
        val c=AgentCoordinator(api,this){_,_->};c.attach(api.result.taskId);advanceUntilIdle()
        assertNull(c.state.value.job);assertTrue(c.state.value.error!!.contains("不属于"))
    }
    @Test fun attachRestorationFencesImmediateTapAndUncertainPostRequiresReconnect()=runTest {
        val api=object:AgentApi() {
            var posts=0
            override suspend fun startAgent(taskId:String,resultId:String,goal:String,quick:Boolean,key:String):AgentJob {
                posts++
                current=current.copy(state="completed")
                throw java.io.IOException("connection lost after accepted request")
            }
            override suspend fun agent(taskId:String,jobId:String?):AgentJob {
                if(posts==0)throw ApiException(404,"NOT_FOUND","none")
                return current
            }
        }
        val c=AgentCoordinator(api,this){_,_->}
        c.attach(api.result.taskId)
        c.start(api.result,"test",true)
        assertEquals(0,api.posts)
        advanceUntilIdle()
        c.start(api.result,"test",true)
        advanceUntilIdle()
        assertTrue(c.state.value.recoveryRequired)
        c.start(api.result,"test",true)
        advanceUntilIdle()
        assertEquals(1,api.posts)
        c.reconnect()
        advanceUntilIdle()
        assertFalse(c.state.value.recoveryRequired)
        assertEquals("completed",c.state.value.job?.state)
    }

    @Test fun stoppingStatePreventsDuplicateStopAndLateCrossTaskAdoption()=runTest {
        val api=object:AgentApi() {
            var cancels=0
            override suspend fun agent(taskId:String,jobId:String?):AgentJob {
                if(jobId==null)throw ApiException(404,"NOT_FOUND","none")
                return current
            }
            override suspend fun cancelAgent(taskId:String,jobId:String):AgentJob {
                cancels++;delay(600);return current.copy(state="cancelled")
            }
        }
        val c=AgentCoordinator(api,this){_,_->}
        c.attach(api.result.taskId);advanceUntilIdle();c.start(api.result,"test",true);runCurrent()
        c.cancel();c.cancel();runCurrent()
        assertTrue(c.state.value.stopping);assertEquals(1,api.cancels)
        advanceUntilIdle()
        assertFalse(c.state.value.stopping);assertEquals("cancelled",c.state.value.job?.state)
    }

    @Test fun quickBudgetAndGoalAreEncodedAsJson() {
        val d=com.google.gson.JsonParser.parseString(AgentJson.startBody("result_test","check \"camera\"",true)).asJsonObject
        assertEquals("check \"camera\"",d.get("goal").asString);assertEquals(90,d.getAsJsonObject("limits").get("seconds").asInt)
    }
    @Test fun agentRefusesMockEnvelope() {
        assertThrows(ContractException::class.java){AgentJson.model("""{"meta":{"data_mode":"mock"},"data":{}}""")}
    }
}
