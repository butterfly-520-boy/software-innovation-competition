package com.example.digitalselection.offline

import com.google.gson.Gson
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import android.net.Uri
import android.os.Build
import com.example.digitalselection.BuildConfig

data class OfflineState(val snapshots:List<SavedAnalysis> = emptyList(),val selected:SavedAnalysis?=null,val plan:LocalPlan?=null,
    val model:PhoneModelStatus=PhoneModelStatus(false,null,0,false),val busy:Boolean=false,val phase:String="",val error:String?=null,
    val checkIndex: Int = 0, val secondOpinion: GapAttempt? = null, val report: GapReport? = null)

class OfflineController(val store:OfflineStore,val model:PhoneModel,private val scope:CoroutineScope) {
    private val mutable=MutableStateFlow(OfflineState());val state=mutable.asStateFlow();private var work:Job?=null;private var epoch=0L
    fun reload(preferred: String? = null) {
        scope.launch {
            val snapshots = withContext(Dispatchers.IO) { store.list() }
            val stored = if (BuildConfig.DEBUG && state.value.report == null)
                withContext(Dispatchers.IO) { model.reportStore.restore(model::readSuite) } else null
            mutable.update { it.copy(snapshots = snapshots, model = model.status(), report = it.report ?: stored) }
            val target = snapshots.find { it.resultId == (preferred ?: state.value.selected?.resultId) } ?: snapshots.firstOrNull()
            if (target != state.value.selected) {
                if (target == null) mutable.update { it.copy(selected = null, plan = null, secondOpinion = null) }
                else select(target)
            }
        }
    }
    fun select(snapshot:SavedAnalysis){if(state.value.busy)return;mutable.update{it.copy(selected=snapshot,plan=store.plan(snapshot.resultId),error=null,checkIndex=0,secondOpinion=null,phase="")}}
    fun selectCheck(index: Int) {
        if (!state.value.busy && index in state.value.selected?.checks.orEmpty().indices)
            mutable.update { it.copy(checkIndex = index, secondOpinion = null, phase = "", error = null) }
    }
    private suspend fun infer(input: GapInput): GapAttempt = measureGaps {
        val raw = model.generate(GapCheck.prompt(input), GapCheck.grammar(input))
        currentCoroutineContext().ensureActive()
        GapCheck.decode(input, raw)
    }
    fun reviewCheck() = start("正在复核档案字段") {
        val check = state.value.selected?.checks.orEmpty().getOrNull(state.value.checkIndex) ?: return@start
        mutable.update { it.copy(secondOpinion = null) }
        model.begin()
        if (!model.loaded) model.load()
        val outcome = infer(check.input)
        currentCoroutineContext().ensureActive()
        mutable.update { it.copy(secondOpinion = outcome, phase = if (outcome.error == null) "复核完成" else "未能完成复核") }
    }
    fun benchmark(asset: String, quick: Boolean, withModel: Boolean) = start("准备同题核查") {
        require(BuildConfig.DEBUG && asset in setOf("gap_benchmark.json", "gap_holdout.json"))
        mutable.update { it.copy(report = null) }
        val suite = withContext(Dispatchers.IO) { model.readSuite(asset) }
        val cases = if (quick) suite.cases.take(5) else suite.cases
        val modelName = if (withModel) model.status().name ?: error("请先导入本机模型") else null
        val loaded = model.loaded
        val loadNanos = if (withModel) {
            mutable.update { it.copy(phase = "正在准备手机模型，加载单独计时") }
            model.begin()
            val start = System.nanoTime()
            if (!loaded) model.load()
            System.nanoTime() - start
        } else null
        var report = GapReport(suite.name, suite.hash, suite.labelOrigin,
            "${Build.MANUFACTURER} ${Build.MODEL} · Android ${Build.VERSION.SDK_INT} · ${BuildConfig.VERSION_NAME} · CPU 4线程",
            modelName, loadNanos, cases.size, warmStart = withModel && loaded)
        mutable.update { it.copy(report = report) }
        try {
            for ((index, item) in cases.withIndex()) {
                currentCoroutineContext().ensureActive()
                mutable.update { it.copy(phase = "第 ${index + 1}/${cases.size} 题 · ${item.input.product}") }
                val rule = withContext(Dispatchers.Default) { measureGaps { GapCheck.rules(item.input) } }
                val prediction = if (withModel) infer(item.input) else null
                currentCoroutineContext().ensureActive()
                report = report.copy(rows = report.rows + GapRow(item, rule, prediction))
                mutable.update { it.copy(report = report) }
                withContext(Dispatchers.IO) { model.reportStore.save(report, suite) }
                if (withModel && report.rows.takeLast(3).count { it.model?.error != null } == 3)
                    error("连续三次模型未返回有效结果，已保留失败记录")
            }
            report = report.copy(status = "finished")
            mutable.update { it.copy(phase = "同题核查结束") }
        } finally {
            if (report.status == "running") report = report.copy(status = if (currentCoroutineContext().isActive) "error" else "cancelled")
            mutable.update { it.copy(report = report) }
            if (report.rows.isNotEmpty()) withContext(NonCancellable + Dispatchers.IO) {
                try { model.reportStore.save(report, suite) }
                catch (_: Exception) { mutable.update { it.copy(error = "无法保存评测进度，请在退出前导出本轮报告。") } }
            }
        }
    }
    fun import(uri:Uri)=start("正在复制并校验模型，首次导入需要等待"){model.import(uri);mutable.update{it.copy(model=model.status(),phase="模型已通过校验")}}
    fun load()=start("正在手机加载模型"){if(!model.loaded)model.load();mutable.update{it.copy(phase="模型已在手机内存中加载")}}
    fun unload()=start("正在释放模型内存"){model.unload();mutable.update{it.copy(phase="已释放模型内存")}}
    fun deleteModel()=start("正在移除模型"){model.delete();mutable.update{it.copy(model=model.status(),phase="模型文件已移除")}}
    fun delete(snapshot:SavedAnalysis){if(state.value.busy)return;scope.launch{withContext(Dispatchers.IO){store.delete(snapshot.resultId)};mutable.update{it.copy(selected=null,plan=null)};reload()}}
    private fun start(phase:String,body:suspend ()->Unit){if(state.value.busy)return;work=scope.launch{mutable.update{it.copy(busy=true,phase=phase,error=null)};try{body()}catch(e:CancellationException){throw e}catch(e:Exception){mutable.update{it.copy(phase="本轮未完成",error=e.message ?: "本机处理未完成")}}finally{mutable.update{it.copy(busy=false)}}}}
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
        mutable.update{it.copy(phase="正在停止本机处理",plan=it.plan?.let { plan ->
            if (plan.state == "running") plan.copy(state="cancelled") else plan
        })}
        work?.invokeOnCompletion{if(epoch==expected)mutable.update{it.copy(busy=false,phase="已停止本轮处理")}}
        if(work==null)mutable.update{it.copy(busy=false,phase="已停止本轮处理")}
    }
}
