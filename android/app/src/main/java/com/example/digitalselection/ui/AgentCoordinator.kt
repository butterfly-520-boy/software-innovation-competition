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
                // A failed model probe should not block restoring a decision or starting a rule check.
                val model=try { api.agentModel() } catch (e: CancellationException) { throw e }
                    catch (_: Exception) { null }
                if(epoch!=expected)return@launch
                mutable.update { it.copy(model=model) }
                val latest=try { api.agent(id,null) } catch(e:ApiException) { if(e.status==404)null else throw e }
                if(latest!=null)follow(id,latest,expected)
            } catch(e:TimeoutCancellationException){if(epoch==expected)mutable.update { it.copy(error="等待超时，请重连查看进度。") }}
            catch(e:CancellationException){throw e}
            catch(e:Exception){if(epoch==expected)mutable.update { it.copy(error=e.message ?: "Agent暂不可用") }}
            finally {if(epoch==expected)mutable.update { it.copy(loading=false) }}
        }
    }
    fun checkModel() {
        val expected=epoch
        scope.launch { try { val model=api.agentModel();if(epoch==expected)mutable.update { it.copy(model=model,error=null) } }
            catch(e:CancellationException){throw e} catch(e:Exception){if(epoch==expected)mutable.update { it.copy(error="模型服务尚未就绪，请在电脑启动离线模型。") }} }
    }
    fun start(result:AnalysisResult,goal:String,quick:Boolean,purchase:Boolean=false,
              confirmedQuotes:List<AgentQuote> = emptyList(), previousJobId:String? = null) {
        if(result.taskId!=taskId || state.value.job?.active==true || state.value.loading ||
            goal.isBlank() || goal.length > 300 || (purchase && result.mode != "live"))return
        if (previousJobId != null && (!purchase || state.value.job?.let {
            it.id == previousJobId && it.decisionFor(result) != null } != true)) {
            mutable.update { it.copy(error="资料或上一轮已变化，请先读取当前结果。") }
            return
        }
        if (confirmedQuotes.isNotEmpty()) {
            val now = java.time.Instant.now()
            if (!purchase || confirmedQuotes.any { quote ->
                    result.alternatives.none(quote::matches) || !freshQuoteAt(quote.observedAt, now)
                }) {
                mutable.update { it.copy(error="京东报价已失效或商品已变化，请重新核价。") }
                return
            }
        }
        watch?.cancel();val expected=++epoch;val key=UUID.randomUUID().toString()
        mutable.update { it.copy(loading=true,error=null,job=null) }
        watch=scope.launch { try {
            val started = when {
                previousJobId != null -> api.continuePurchase(result.taskId,result.id,goal.trim(),key,previousJobId,confirmedQuotes)
                confirmedQuotes.isNotEmpty() -> api.startPurchaseAgent(result.taskId,result.id,goal.trim(),key,confirmedQuotes)
                purchase -> api.startPurchaseAgent(result.taskId,result.id,goal.trim(),key)
                else -> api.startAgent(result.taskId,result.id,goal,quick,key)
            }
            if (started.baseResultId != result.id || started.mode != (if (purchase) "purchase" else "audit") ||
                (previousJobId!=null && started.previousJobId!=previousJobId))
                throw ContractException("任务版本或模式不匹配，请重新读取。")
            follow(result.taskId,started,expected)
        } catch(e:TimeoutCancellationException){if(epoch==expected)mutable.update { it.copy(error="等待超时，请重连查看进度。") }}
            catch(e:CancellationException){throw e} catch(e:Exception){if(epoch==expected)mutable.update { it.copy(error=e.message ?: "补查未启动，可重试查看任务") }}
            finally {if(epoch==expected)mutable.update { it.copy(loading=false) }} }
    }
    private suspend fun follow(id:String,first:AgentJob,expected:Long) {
        withTimeout(360_000) {
            var current=first
            while(epoch==expected) {
                if(current.taskId!=id || current.id!=first.id || current.baseResultId!=first.baseResultId ||
                    current.mode!=first.mode || current.previousJobId!=first.previousJobId)throw ContractException("Agent记录不属于当前任务或上轮需求")
                mutable.update { it.copy(job=current,loading=false,error=null) }
                if (!current.active) {
                    notifyAnalysis(current)
                    return@withTimeout
                }
                delay(1500);current=api.agent(id,first.id)
            }
        }
    }
    // An accepted refresh can keep running on the server after Stop or a time limit.
    // The analysis coordinator fetches the latest task and validates its revision/run.
    private fun notifyAnalysis(job: AgentJob) {
        if (job.resultId != job.baseResultId || (job.usage["analysis_updates"] ?: 0) > 0)
            onResult(job.taskId, job.resultId)
    }
    fun reconnect() {val id=taskId ?: return;taskId=null;attach(id)}
    fun cancel() {
        val job=state.value.job ?: return;val expected=epoch
        scope.launch { try {
            val stopped=api.cancelAgent(job.taskId,job.id)
            if (stopped.id != job.id || stopped.taskId != job.taskId || stopped.mode != job.mode ||
                stopped.baseResultId != job.baseResultId || stopped.previousJobId != job.previousJobId || stopped.active) throw ContractException("停止状态未确认")
            if(epoch==expected) {watch?.cancel();++epoch;mutable.update { it.copy(job=stopped,loading=false,error=null) };notifyAnalysis(stopped)}
        } catch(e:CancellationException){throw e} catch(e:Exception){if(epoch==expected)mutable.update { it.copy(error="停止请求未确认，请重连查看任务状态。") }} }
    }
}
