package com.example.digitalselection.offline

import com.google.gson.Gson
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import android.net.Uri

data class OfflineState(val snapshots:List<SavedAnalysis> = emptyList(),val selected:SavedAnalysis?=null,val plan:LocalPlan?=null,
    val model:PhoneModelStatus=PhoneModelStatus(false,null,0,false),val busy:Boolean=false,val phase:String="",val error:String?=null)

class OfflineController(val store:OfflineStore,val model:PhoneModel,private val scope:CoroutineScope) {
    private val mutable=MutableStateFlow(OfflineState());val state=mutable.asStateFlow();private var work:Job?=null;private var epoch=0L
    fun reload(){scope.launch{val snapshots=withContext(Dispatchers.IO){store.list()};mutable.update{it.copy(snapshots=snapshots,model=model.status())};if(state.value.selected==null)snapshots.firstOrNull()?.let{select(it)}}}
    fun select(snapshot:SavedAnalysis){if(state.value.busy)return;mutable.update{it.copy(selected=snapshot,plan=store.plan(snapshot.resultId),error=null)}}
    fun import(uri:Uri)=start("正在复制并校验模型，首次导入需要等待"){model.import(uri);mutable.update{it.copy(model=model.status(),phase="模型已通过校验")}}
    fun load()=start("正在手机加载模型"){if(!model.loaded)model.load();mutable.update{it.copy(phase="模型已在手机内存中加载")}}
    fun unload()=start("正在释放模型内存"){model.unload();mutable.update{it.copy(phase="已释放模型内存")}}
    fun deleteModel()=start("正在移除模型"){model.delete();mutable.update{it.copy(model=model.status(),phase="模型文件已移除")}}
    fun delete(snapshot:SavedAnalysis){if(state.value.busy)return;scope.launch{withContext(Dispatchers.IO){store.delete(snapshot.resultId)};mutable.update{it.copy(selected=null,plan=null)};reload()}}
    private fun start(phase:String,body:suspend ()->Unit){if(state.value.busy)return;work=scope.launch{mutable.update{it.copy(busy=true,phase=phase,error=null)};try{body()}catch(e:CancellationException){throw e}catch(e:Exception){mutable.update{it.copy(error=e.message ?: "本机处理未完成")}}finally{mutable.update{it.copy(busy=false)}}}}
    fun run(goal:String) {
        val snapshot=state.value.selected ?: return;if(state.value.busy || goal.isBlank())return
        model.begin();val expected=++epoch;val steps=mutableListOf<LocalStep>();val started=System.nanoTime()
        work=scope.launch {
            mutable.update{it.copy(busy=true,error=null,plan=null,phase="正在手机加载模型")}
            try {
                if(!model.loaded)model.load()
                val signatures=mutableSetOf<LocalAction>()
                for(index in 0 until 3){
                    ensureActive();check((System.nanoTime()-started)/1_000_000<120_000){"达到本轮120秒时限"}
                    mutable.update{it.copy(phase="手机本机推理 · 第${index+1}/3步")}
                    val remaining=120_000-(System.nanoTime()-started)/1_000_000
                    val output=model.generate(LocalTools.prompt(snapshot,goal,steps),LocalTools.grammar(snapshot),remaining)
                    ensureActive();if(expected!=epoch)return@launch
                    val action=Gson().fromJson(output,LocalAction::class.java);LocalTools.validate(action,snapshot)
                    if(!signatures.add(action))break
                    steps.add(LocalStep(action,LocalTools.execute(action,snapshot)))
                    val plan=LocalPlan(snapshot.resultId,goal,steps.toList(),"running",model.status().name.orEmpty(),(System.nanoTime()-started)/1_000_000)
                    mutable.update{it.copy(plan=plan)}
                    if(action.action=="finish")break
                }
                val plan=LocalPlan(snapshot.resultId,goal,steps.toList(),"completed",model.status().name.orEmpty(),(System.nanoTime()-started)/1_000_000)
                withContext(Dispatchers.IO){store.savePlan(plan)}
                if(expected==epoch)mutable.update{it.copy(plan=plan,phase="本轮离线核查完成；最多三步，未访问网络")}
            } catch(e:CancellationException){throw e}
            catch(e:Exception){if(expected==epoch)mutable.update{it.copy(error=e.message ?: "模型未返回有效动作",phase="本轮未完成，未使用规则或云端响应冒充模型")}}
            finally{if(expected==epoch)mutable.update{it.copy(busy=false)}}
        }
    }
    fun cancel(){
        if(!state.value.busy)return
        val expected=++epoch;model.cancel();work?.cancel()
        mutable.update{it.copy(phase="正在停止本机处理",plan=it.plan?.copy(state="cancelled"))}
        work?.invokeOnCompletion{if(epoch==expected)mutable.update{it.copy(busy=false,phase="已停止本轮处理")}}
        if(work==null)mutable.update{it.copy(busy=false,phase="已停止本轮处理")}
    }
}
