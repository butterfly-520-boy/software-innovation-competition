package com.example.digitalselection.ui

import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import java.util.UUID

data class AgentState(val model:AgentModelInfo?=null,val job:AgentJob?=null,val loading:Boolean=false,val error:String?=null)

class AgentCoordinator(private val api:ShoppingApi,private val scope:CoroutineScope,private val onResult:(String,String)->Unit) {
    private val mutable=MutableStateFlow(AgentState());val state=mutable.asStateFlow()
    private var taskId:String?=null;private var watch:Job?=null;private var epoch=0L
    fun attach(id:String?) {
        if(taskId==id)return
        taskId=id;watch?.cancel();val expected=++epoch;mutable.value=AgentState()
        if(id==null)return
        watch=scope.launch {
            try {
                mutable.update { it.copy(loading=true) }
                val model=api.agentModel()
                if(epoch!=expected)return@launch
                mutable.update { it.copy(model=model) }
                val latest=try { api.agent(id,null) } catch(e:ApiException) { if(e.status==404)null else throw e }
                if(latest!=null)follow(id,latest,expected)
            } catch(e:CancellationException){throw e}
            catch(e:Exception){if(epoch==expected)mutable.update { it.copy(error=e.message ?: "Agent暂不可用") }}
            finally {if(epoch==expected)mutable.update { it.copy(loading=false) }}
        }
    }
    fun checkModel() {
        val expected=epoch
        scope.launch { try { val model=api.agentModel();if(epoch==expected)mutable.update { it.copy(model=model,error=null) } }
            catch(e:CancellationException){throw e} catch(e:Exception){if(epoch==expected)mutable.update { it.copy(error="模型服务尚未就绪，请在电脑启动离线模型。") }} }
    }
    fun start(result:AnalysisResult,goal:String,quick:Boolean) {
        if(result.taskId!=taskId || state.value.job?.active==true)return
        watch?.cancel();val expected=++epoch;val key=UUID.randomUUID().toString()
        mutable.update { it.copy(loading=true,error=null) }
        watch=scope.launch { try { follow(result.taskId,api.startAgent(result.taskId,result.id,goal,quick,key),expected) }
            catch(e:CancellationException){throw e} catch(e:Exception){if(epoch==expected)mutable.update { it.copy(error=e.message ?: "补查未启动，可重试查看任务") }}
            finally {if(epoch==expected)mutable.update { it.copy(loading=false) }} }
    }
    private suspend fun follow(id:String,first:AgentJob,expected:Long) {
        withTimeout(360_000) {
            var current=first
            while(epoch==expected) {
                if(current.taskId!=id || current.id!=first.id)throw ContractException("Agent记录不属于当前任务")
                mutable.update { it.copy(job=current,loading=false,error=null) }
                if(!current.active) { if(current.resultId!=current.baseResultId)onResult(id,current.resultId);return@withTimeout }
                delay(1500);current=api.agent(id,first.id)
            }
        }
    }
    fun reconnect() {val id=taskId ?: return;taskId=null;attach(id)}
    fun cancel() {
        val job=state.value.job ?: return;val expected=epoch
        scope.launch { try {
            val stopped=api.cancelAgent(job.taskId,job.id)
            if(epoch==expected) {watch?.cancel();++epoch;mutable.update { it.copy(job=stopped,loading=false,error=null) };if(stopped.resultId!=stopped.baseResultId)onResult(stopped.taskId,stopped.resultId)}
        } catch(e:CancellationException){throw e} catch(e:Exception){if(epoch==expected)mutable.update { it.copy(error="停止请求未确认，请重连查看任务状态。") }} }
    }
}
