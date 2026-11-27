package com.example.digitalselection

import android.app.Activity
import android.app.Instrumentation
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.graphics.Bitmap
import android.view.WindowManager
import androidx.core.content.FileProvider
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.espresso.Espresso.closeSoftKeyboard
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.google.gson.*
import okhttp3.*
import org.junit.*
import org.junit.Assert.*
import org.junit.runner.RunWith
import org.junit.runners.MethodSorters
import java.io.File
import java.util.concurrent.TimeUnit

/** Picker result is a controlled image; OCR/API/worker/database are real. No user gallery reads. */
@RunWith(AndroidJUnit4::class)
@FixMethodOrder(MethodSorters.NAME_ASCENDING)
class ScreenshotDeviceTest {
    @get:Rule val compose=createAndroidComposeRule<MainActivity>()
    private val inst get()=InstrumentationRegistry.getInstrumentation()
    private val ctx get()=inst.targetContext
    private val args get()=InstrumentationRegistry.getArguments()
    private val session get()=ctx.getSharedPreferences("connection",0).getString("session",null)!!
    private val client=OkHttpClient.Builder().connectTimeout(5,TimeUnit.SECONDS).readTimeout(10,TimeUnit.SECONDS).build()
    private fun get(path: String): JsonObject {
        client.newCall(Request.Builder().url("http://127.0.0.1:8765/v1/live$path").header("X-Client-Session",session).build()).execute().use { r ->
            check(r.isSuccessful) { "HTTP ${r.code}" };return JsonParser.parseString(r.body!!.string()).asJsonObject.getAsJsonObject("data")
        }
    }
    private fun dialog()=compose.onAllNodes(isDialog()).fetchSemanticsNodes().isNotEmpty()
    private fun click(tag: String) {
        val node=compose.onNodeWithTag(tag)
        if(dialog()) { if(runCatching { node.assertIsDisplayed() }.isFailure) node.performScrollTo() }
        else compose.onNodeWithTag("analysis_screen").performScrollToNode(hasTestTag(tag))
        if(runCatching { node.assertIsDisplayed() }.isFailure) node.performScrollTo()
        node.assertIsDisplayed().performSemanticsAction(SemanticsActions.OnClick) { it() }
    }
    private fun scroll(tag: String) { compose.onNodeWithTag("analysis_screen").performScrollToNode(hasTestTag(tag));compose.onNodeWithTag(tag).assertIsDisplayed() }
    private fun shot(name: String,isModal: Boolean=false) {
        val bitmap=(if(isModal)compose.onNode(isDialog()) else compose.onRoot()).captureToImage().asAndroidBitmap()
        val file=File(ctx.cacheDir,"screenshot-device/$name.png");file.parentFile!!.mkdirs();file.outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG,100,it) }
    }
    private fun save(name: String,data: JsonObject) {
        val file=File(ctx.cacheDir,"screenshot-device/$name.json");file.parentFile!!.mkdirs();file.writeText(GsonBuilder().setPrettyPrinting().create().toJson(data))
    }
    private fun waitTask(id: String?=null,prior: Set<String> = emptySet(),revision: Int=1): JsonObject {
        var found: JsonObject?=null
        compose.waitUntil(150_000) {
            found=if(id!=null)get("/tasks/$id") else get("/tasks?limit=20").getAsJsonArray("items").map { it.asJsonObject }.firstOrNull { it.get("task_id").asString !in prior }
            found?.let { it.get("revision").asInt>=revision && it.getAsJsonObject("active_run").get("state").asString !in listOf("queued","running") } ?: false
        }
        val t=found!!;assertEquals(t.toString(),"succeeded",t.getAsJsonObject("active_run").get("state").asString)
        try {
            compose.waitUntil(20_000) { runCatching { scroll("analysis_result");compose.onNodeWithTag("analysis_result").assertContentDescriptionEquals("result:${t.get("latest_result_id").asString}") }.isSuccess }
        } catch(e: Exception) {
            val file=File(ctx.cacheDir,"screenshot-device/wait-ui-failure.txt");file.parentFile!!.mkdirs()
            file.writeText("expected result: ${t.get("latest_result_id").asString}\nactivity: ${compose.activity.lifecycle.currentState}\n"+runCatching { compose.onRoot().printToString() }.getOrDefault("No root"))
            runCatching { shot("wait-ui-failure") }
            throw e
        }
        return t
    }
    private fun copy(url: String) {
        require(url.startsWith("https://item.jd.com/"))
        compose.runOnUiThread { ctx.getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("公开验收链接",url)) }
    }
    private fun latest()=get("/tasks?limit=1").getAsJsonArray("items")[0].asJsonObject
    private fun importControlledImage(): JsonObject {
        val knownAssets=latest().getAsJsonArray("source_documents").map { it.asJsonObject.get("asset_id") }.filter { it!=null && !it.isJsonNull }.map { it.asString }.toSet()
        val file=File(ctx.cacheDir,"ocr-fixtures/controlled-shopping.png");file.parentFile!!.mkdirs()
        inst.context.assets.open("controlled-shopping.png").use { input -> file.outputStream().use { input.copyTo(it) } }
        val uri=FileProvider.getUriForFile(ctx,ctx.packageName+".ocrfixtures",file)
        val monitor=object : Instrumentation.ActivityMonitor() {
            override fun onStartActivity(intent: Intent?): Instrumentation.ActivityResult? {
                val action=intent?.action.orEmpty()
                if(action.endsWith("PICK_IMAGES") || action==Intent.ACTION_OPEN_DOCUMENT || action==Intent.ACTION_GET_CONTENT)
                    return Instrumentation.ActivityResult(Activity.RESULT_OK,Intent().setDataAndType(uri,"image/png").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
                return null
            }
        }
        inst.addMonitor(monitor)
        try { click("upload_screenshot") } finally { inst.removeMonitor(monitor) }
        compose.waitUntil(80_000) { runCatching { compose.onNodeWithTag("confirm_screenshot").assertIsEnabled() }.isSuccess }
        val t=latest();val asset=t.getAsJsonArray("source_documents").map { it.asJsonObject.get("asset_id") }.filter { it!=null && !it.isJsonNull }.map { it.asString }.single { it !in knownAssets }
        val report=get("/assets/$asset/ocr?task_id=${t.get("task_id").asString}")
        assertTrue(report.get("model_version").asString.startsWith("RapidOCR-"))
        assertTrue(report.get("inference_offline").asBoolean)
        return report
    }
    @Before fun keepOwnAppResumed() {
        compose.activityRule.scenario.recreate();compose.activityRule.scenario.moveToState(androidx.lifecycle.Lifecycle.State.RESUMED)
        compose.runOnUiThread { compose.activity.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }
    }
    @Test fun aTwoProductsImageAssociationEvidenceAndCorrection() {
        val prior=get("/tasks?limit=20").getAsJsonArray("items").map { it.asJsonObject.get("task_id").asString }.toSet()
        copy(args.getString("first_url")!!);click("paste_product_link"); click("analyze_shared_product");val one=waitTask(prior=prior)
        copy(args.getString("second_url")!!);click("add_comparison_product");val two=waitTask(one.get("task_id").asString,revision=one.get("revision").asInt+1)
        val result=get("/tasks/${two.get("task_id").asString}/results/${two.get("latest_result_id").asString}")
        assertEquals(2,result.getAsJsonArray("alternatives").size())
        val report=importControlledImage();val aid=report.get("asset_id").asString
        shot("ocr-review",true)
        val targets=report.getAsJsonArray("matching_products").map { it.asJsonObject }
        val good=targets.single { it.get("match").asString in listOf("exact_variant","model_reference") }.get("product_id").asString
        val bad=targets.first { it.get("match").asString=="rejected" }.get("product_id").asString
        click("ocr_target_$bad");click("confirm_screenshot")
        compose.waitUntil(15_000) { compose.onAllNodesWithText("不一致",substring=true).fetchSemanticsNodes().isNotEmpty() }
        click("ocr_target_$good")
        compose.onNodeWithTag("ocr_conditions_input").performScrollTo().performTextReplacement("受控测试样张，非真实市场报价")
        closeSoftKeyboard();click("confirm_screenshot")
        val done=waitTask(two.get("task_id").asString,revision=two.get("revision").asInt+2)
        val id=done.get("task_id").asString;val oldResult=get("/tasks/$id/results/${done.get("latest_result_id").asString}")
        assertEquals(2,oldResult.getAsJsonArray("alternatives").size())
        val quote=get("/tasks/$id/prices").getAsJsonArray("quotes").map { it.asJsonObject }.single { it.get("asset_id")?.isJsonNull==false && it.get("asset_id").asString==aid }
        assertEquals(good,quote.get("product_id").asString);assertEquals("image_capture_time_unknown",quote.get("freshness").asString)
        click("result_tab_3");val key=quote.get("quote_key").asString
        compose.waitUntil(20_000) { compose.onAllNodesWithTag("price_amount_$key").fetchSemanticsNodes().isNotEmpty() }
        scroll("price_amount_$key");compose.onNodeWithTag("price_amount_$key").assertTextEquals("CNY 6999.00");shot("confirmed-image-price")
        click("price_evidence_$key")
        compose.waitUntil(15_000) { compose.onAllNodesWithTag("screenshot_preview").fetchSemanticsNodes().isNotEmpty() }
        shot("image-evidence",true);click("toggle_evidence_image");shot("full-image-evidence",true)
        compose.onNodeWithText("关闭").performSemanticsAction(SemanticsActions.OnClick) { it() }
        click("edit_screenshot_$aid")
        compose.waitUntil(15_000) { runCatching { compose.onNodeWithTag("confirm_screenshot").assertIsEnabled() }.isSuccess }
        compose.onNodeWithTag("ocr_amount_input").performScrollTo().performTextReplacement("6899.00");closeSoftKeyboard();click("confirm_screenshot")
        val corrected=waitTask(id,revision=done.get("revision").asInt+1)
        val updated=get("/tasks/$id/prices").getAsJsonArray("quotes").map { it.asJsonObject }.single { it.get("asset_id")?.isJsonNull==false && it.get("asset_id").asString==aid }
        assertEquals("6899.00",updated.get("amount").asString);assertEquals(3,updated.get("ocr_revision").asInt)
        assertEquals(oldResult,get("/tasks/$id/results/${done.get("latest_result_id").asString}"))
        click("result_tab_3");scroll("price_amount_${updated.get("quote_key").asString}");shot("corrected-image-price")
        save("screenshot-journey",JsonObject().apply { addProperty("task_id",id);addProperty("fake_ocr",false);addProperty("controlled_image_not_market_quote",true);addProperty("picker_result_stubbed",true);addProperty("gallery_ui_verified",false);addProperty("old_result_preserved",true);add("ocr_report",report);add("initial_quote",quote);add("corrected_quote",updated);addProperty("task_revision",corrected.get("revision").asInt) })
    }
    @Test fun bInstallmentCannotBecomeProductTotal() {
        compose.waitUntil(20_000) { compose.onAllNodesWithTag("analysis_result").fetchSemanticsNodes().isNotEmpty() }
        val before=latest();val report=importControlledImage();val aid=report.get("asset_id").asString
        val candidate=report.getAsJsonArray("candidates").map { it.asJsonObject }.single { it.get("price_kind").asString=="installment" }
        click("ocr_candidate_${candidate.get("candidate_id").asString}")
        closeSoftKeyboard();click("confirm_screenshot")
        val task=waitTask(before.get("task_id").asString,revision=before.get("revision").asInt+2);val id=task.get("task_id").asString
        val quotes=get("/tasks/$id/prices").getAsJsonArray("quotes").map { it.asJsonObject }
        val q=quotes.single { it.get("asset_id")?.isJsonNull==false && it.get("asset_id").asString==aid }
        assertEquals("not_total_price",q.get("selection").asString);assertEquals(0,q.getAsJsonArray("evidence_refs").size())
        val result=get("/tasks/$id/results/${task.get("latest_result_id").asString}")
        assertFalse(result.getAsJsonArray("blocks").map { it.asJsonObject }.filter { it.get("metric_id")?.asString=="purchase_cost" }.flatMap { it.getAsJsonArray("data").map { d -> d.asJsonObject.getAsJsonObject("value") } }.any { it.get("amount")?.asString=="583.25" })
        click("result_tab_3");scroll("price_status_${q.get("quote_key").asString}");compose.onNodeWithTag("price_status_${q.get("quote_key").asString}").assertTextEquals("分期或定金，不作为整价");shot("installment-excluded")
        save("installment-journey",JsonObject().apply { addProperty("task_id",id);add("quote",q);addProperty("excluded_from_total_price",true);addProperty("picker_result_stubbed",true) })
    }
}
