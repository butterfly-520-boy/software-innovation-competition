package com.example.digitalselection

import android.graphics.Bitmap
import android.net.Uri
import android.content.Context
import android.view.WindowManager
import android.view.inputmethod.InputMethodManager
import androidx.compose.ui.test.*
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.example.digitalselection.offline.*
import com.google.gson.*
import kotlinx.coroutines.runBlocking
import org.junit.*
import org.junit.Assert.*
import org.junit.runner.RunWith
import java.io.File

@RunWith(AndroidJUnit4::class)
class PhoneOfflineDeviceTest {
    @get:Rule val compose=createAndroidComposeRule<MainActivity>()
    private val context get()=InstrumentationRegistry.getInstrumentation().targetContext
    private val out get()=File(context.cacheDir,"phone-offline-device").apply{mkdirs()}
    private fun scroll(tag:String){compose.onNodeWithTag(if(compose.onAllNodesWithTag("offline_screen").fetchSemanticsNodes().isNotEmpty())"offline_screen" else "analysis_screen").performScrollToNode(hasTestTag(tag));val n=compose.onNodeWithTag(tag);if(runCatching{n.assertIsDisplayed()}.isFailure)n.performScrollTo()}
    private fun click(tag:String){scroll(tag);compose.onNodeWithTag(tag).performSemanticsAction(SemanticsActions.OnClick){it()}}
    private fun shot(name:String){File(out,"$name.png").outputStream().use{compose.onAllNodes(isRoot()).onLast().captureToImage().asAndroidBitmap().compress(Bitmap.CompressFormat.PNG,100,it)}}
    @Test fun aRealPhoneModelWorksWithBackendUnavailable(){
        compose.runOnUiThread{compose.activity.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)}
        compose.waitUntil(40_000){runCatching{scroll("offline_saved_notice");compose.onNodeWithTag("offline_saved_notice").assertIsDisplayed()}.isSuccess}
        val prefs=context.getSharedPreferences("connection",0);val scope=prefs.getString("base_url",BuildConfig.API_BASE_URL).orEmpty()+"|"+prefs.getString("session",null)
        val store=OfflineStore(context.filesDir,scope);assertTrue(store.list().isNotEmpty())
        val model=PhoneModel(context);val file=File(context.filesDir,"phone-import.gguf");assertTrue("Official model must be staged",file.isFile)
        val imported=runBlocking{model.import(Uri.fromFile(file))};assertTrue(imported.verified);file.delete()
        File(out,"ready.json").writeText("{\"model_imported\":true,\"snapshot_saved\":true}")
        compose.waitUntil(90_000){File(out,"backend-stopped.json").exists()}
        compose.activityRule.scenario.recreate();compose.waitForIdle()
        click("open_phone_offline")
        compose.waitUntil(15_000){compose.onAllNodesWithTag("run_phone_model").fetchSemanticsNodes().isNotEmpty()}
        scroll("offline_goal");compose.onNodeWithTag("offline_goal").performTextReplacement("核对现有证据，指出需要补充的测试条件，不能查网络。")
        compose.runOnUiThread{(context.getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager).hideSoftInputFromWindow(compose.activity.window.decorView.windowToken,0)}
        click("run_phone_model")
        compose.waitUntil(180_000){compose.onAllNodesWithTag("offline_plan_status").fetchSemanticsNodes().any{node->node.config.getOrElse(androidx.compose.ui.semantics.SemanticsProperties.Text){emptyList()}.any{it.text.contains("completed")}} || compose.onAllNodesWithTag("offline_error").fetchSemanticsNodes().isNotEmpty()}
        assertTrue("Local model returned error",compose.onAllNodesWithTag("offline_error").fetchSemanticsNodes().isEmpty())
        scroll("offline_plan_status");compose.onNodeWithTag("offline_plan_status").assertTextContains("completed",substring=true);shot("local-plan")
        val saved=store.list().first();val plan=store.plan(saved.resultId)!!;assertEquals("completed",plan.state);assertTrue(plan.steps.isNotEmpty());plan.steps.forEach{LocalTools.validate(it.action,saved)}
        // Reopen while backend is still stopped: recover persisted local plan.
        compose.onNodeWithText("返回").performScrollTo().performClick();click("open_phone_offline");scroll("offline_plan_status");compose.onNodeWithTag("offline_plan_status").assertTextContains("completed",substring=true)
        click("run_phone_model")
        compose.waitUntil(15_000){compose.onAllNodesWithTag("offline_phase").fetchSemanticsNodes().any{node->node.config.getOrElse(androidx.compose.ui.semantics.SemanticsProperties.Text){emptyList()}.any{it.text.contains("本机推理")}}}
        click("stop_phone_model")
        compose.waitUntil(15_000){runCatching{compose.onNodeWithTag("offline_phase").assertTextEquals("已停止本轮处理")}.isSuccess};shot("local-cancelled")
        File(out,"journey.json").writeText(GsonBuilder().setPrettyPrinting().create().toJson(mapOf("real_phone_model" to true,"backend_available" to false,"model" to imported,"plan" to plan,"cache_restored_offline" to true,"cancel_verified" to true,"model_picker_simulated" to true,"model_import_sha_verified" to true)))
    }
}
