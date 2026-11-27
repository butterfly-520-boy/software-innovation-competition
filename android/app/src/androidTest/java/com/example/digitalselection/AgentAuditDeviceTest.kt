package com.example.digitalselection

import android.graphics.Bitmap
import android.view.WindowManager
import android.view.inputmethod.InputMethodManager
import android.content.Context
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.google.gson.*
import okhttp3.*
import org.junit.*
import org.junit.Assert.*
import org.junit.runner.RunWith
import java.io.File
import java.util.concurrent.TimeUnit

@RunWith(AndroidJUnit4::class)
class AgentAuditDeviceTest {
    @get:Rule val compose=createAndroidComposeRule<MainActivity>()
    private val context get()=InstrumentationRegistry.getInstrumentation().targetContext
    private val session get()=context.getSharedPreferences("connection",0).getString("session",null)!!
    private val client=OkHttpClient.Builder().readTimeout(12,TimeUnit.SECONDS).build()
    private fun get(path:String):JsonObject=client.newCall(Request.Builder().url("http://127.0.0.1:8765/v1/live$path").header("X-Client-Session",session).build()).execute().use {r->check(r.isSuccessful){"HTTP ${r.code}"};JsonParser.parseString(r.body!!.string()).asJsonObject.getAsJsonObject("data")}
    private fun scroll(tag:String) {compose.onNodeWithTag("analysis_screen").performScrollToNode(hasTestTag(tag));val n=compose.onNodeWithTag(tag);if(runCatching{n.assertIsDisplayed()}.isFailure)n.performScrollTo();n.assertIsDisplayed()}
    private fun click(tag:String){scroll(tag);compose.onNodeWithTag(tag).performSemanticsAction(SemanticsActions.OnClick){it()}}
    private fun shot(name:String){val p=File(context.cacheDir,"agent-audit-device/$name.png");p.parentFile!!.mkdirs();p.outputStream().use{compose.onAllNodes(isRoot()).onLast().captureToImage().asAndroidBitmap().compress(Bitmap.CompressFormat.PNG,100,it)}}
    private fun save(name:String,data:JsonObject){val p=File(context.cacheDir,"agent-audit-device/$name.json");p.parentFile!!.mkdirs();p.writeText(GsonBuilder().setPrettyPrinting().create().toJson(data))}
    private fun uiResult(id:String){compose.waitUntil(40_000){runCatching{scroll("analysis_result");compose.onNodeWithTag("analysis_result").assertContentDescriptionEquals("result:$id")}.isSuccess}}
    private fun goal(text:String){scroll("agent_goal");compose.onNodeWithTag("agent_goal").performTextReplacement(text);compose.runOnUiThread{(context.getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager).hideSoftInputFromWindow(compose.activity.window.decorView.windowToken,0)}}
    @Test fun actualModelRefreshAuditRecoveryAndCancel(){
        compose.runOnUiThread{compose.activity.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)}
        val prior=get("/tasks?limit=50").getAsJsonArray("items").map{it.asJsonObject.get("task_id").asString}.toSet()
        compose.waitUntil(20_000){compose.onAllNodesWithTag("query_input").fetchSemanticsNodes().isNotEmpty() || compose.onAllNodesWithText("修改条件").fetchSemanticsNodes().isNotEmpty()}
        if(compose.onAllNodesWithTag("query_input").fetchSemanticsNodes().isEmpty()){scroll("analysis_result");compose.onNodeWithText("修改条件").performClick()}
        scroll("query_input");compose.onNodeWithTag("query_input").performTextReplacement("Apple iPhone 17 Pro")
        compose.runOnUiThread{(context.getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager).hideSoftInputFromWindow(compose.activity.window.decorView.windowToken,0)}
        click("start_analysis")
        var task:JsonObject?=null
        compose.waitUntil(180_000){task=get("/tasks?limit=50").getAsJsonArray("items").map{it.asJsonObject}.firstOrNull{it.get("task_id").asString !in prior};task?.getAsJsonObject("active_run")?.get("state")?.asString=="succeeded"}
        val tid=task!!.get("task_id").asString;val old=task!!.get("latest_result_id").asString;uiResult(old)
        val audit=get("/tasks/$tid/results/$old/audit");assertTrue(audit.getAsJsonArray("groups").size()>0)
        click("result_tab_1");click("evidence_audit_view");scroll("evidence_audit_panel");shot("audit")
        compose.onNodeWithText("核对与资料缺口").assertIsDisplayed()
        click("result_tab_2");compose.onNodeWithTag("analysis_screen").performScrollToNode(hasText("原文记录 1 · 查看数值、配置和来源"));compose.onNodeWithText("原文记录 1 · 查看数值、配置和来源").performClick()
        compose.waitUntil(20_000){compose.onAllNodesWithText("证据详情").fetchSemanticsNodes().isNotEmpty()};shot("evidence");compose.onNodeWithText("关闭").performClick()
        goal("请重新读取当前来源并更新分析，然后结束本轮；不要重复刷新。")
        compose.waitUntil(20_000){runCatching{scroll("start_agent");compose.onNodeWithTag("start_agent").assertIsEnabled()}.isSuccess}
        click("start_agent")
        var job:JsonObject?=null
        compose.waitUntil(240_000){job=runCatching{get("/tasks/$tid/agents/latest")}.getOrNull();job?.get("state")?.asString in listOf("completed","needs_input","failed","budget_exhausted")}
        val finished=job!!;assertEquals(finished.toString(),"completed",finished.get("state").asString)
        assertEquals(1,finished.getAsJsonObject("usage").get("analysis_updates").asInt)
        val updated=finished.get("current_result_id").asString;assertNotEquals(old,updated);uiResult(updated)
        assertEquals(audit,get("/tasks/$tid/results/$old/audit"));assertEquals(updated,get("/tasks/$tid/results/$updated/audit").get("result_id").asString)
        scroll("agent_records");click("agent_records");shot("agent-completed")
        compose.activityRule.scenario.recreate();compose.waitForIdle();uiResult(updated)
        compose.waitUntil(20_000){runCatching{scroll("agent_state");compose.onNodeWithTag("agent_state").assertTextEquals("本轮已结束")}.isSuccess};shot("agent-restored")
        goal("先核对证据，再查找该手机官方来源与媒体实测，最后刷新分析。")
        click("start_agent");compose.waitUntil(15_000){compose.onAllNodesWithTag("cancel_agent").fetchSemanticsNodes().isNotEmpty()};compose.waitUntil(15_000){get("/tasks/$tid/agents/latest").getAsJsonObject("usage").get("model_calls").asInt>=1};click("cancel_agent")
        compose.waitUntil(15_000){runCatching{get("/tasks/$tid/agents/latest").get("state").asString=="cancelled"}.getOrDefault(false)}
        val cancelled=get("/tasks/$tid/agents/latest");assertTrue(cancelled.getAsJsonObject("usage").get("model_calls").asInt>=1);assertNotEquals(finished.get("job_id"),cancelled.get("job_id"))
        compose.waitUntil(10_000){runCatching{scroll("agent_state");compose.onNodeWithTag("agent_state").assertTextEquals("已停止")}.isSuccess};shot("agent-cancelled")
        save("journey",JsonObject().apply{addProperty("task_id",tid);addProperty("fake_api",false);addProperty("fake_model",false);addProperty("input_origin","project-owned UI test query");addProperty("old_audit_preserved",true);addProperty("automatic_result_update",true);addProperty("recreated_activity_restored_job",true);add("completed_job",finished);add("cancelled_job",cancelled)})
    }
}
