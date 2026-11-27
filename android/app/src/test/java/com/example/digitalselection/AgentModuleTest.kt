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
    @Test fun quickBudgetAndGoalAreEncodedAsJson() {
        val d=com.google.gson.JsonParser.parseString(AgentJson.startBody("result_test","check \"camera\"",true)).asJsonObject
        assertEquals("check \"camera\"",d.get("goal").asString);assertEquals(90,d.getAsJsonObject("limits").get("seconds").asInt)
    }
    @Test fun agentRefusesMockEnvelope() {
        assertThrows(ContractException::class.java){AgentJson.model("""{"meta":{"data_mode":"mock"},"data":{}}""")}
    }
}
