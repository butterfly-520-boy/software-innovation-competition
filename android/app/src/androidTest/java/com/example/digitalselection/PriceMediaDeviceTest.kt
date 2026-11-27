package com.example.digitalselection

import android.content.ClipData
import android.content.ClipboardManager
import android.view.WindowManager
import android.graphics.Bitmap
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
import org.junit.runners.MethodSorters
import java.io.File
import java.util.concurrent.TimeUnit

/** Explicit public test links -> app UI -> actual API/worker/MySQL/Redis. No fake API. */
@RunWith(AndroidJUnit4::class)
@FixMethodOrder(MethodSorters.NAME_ASCENDING)
class PriceMediaDeviceTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()
    private val context get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val args get() = InstrumentationRegistry.getArguments()
    private val client = OkHttpClient.Builder().connectTimeout(5,TimeUnit.SECONDS).readTimeout(10,TimeUnit.SECONDS).build()
    private val session get() = context.getSharedPreferences("connection",0).getString("session",null)!!
    private fun trace(message: String) {
        val file=File(context.cacheDir,"price-media-device/progress.txt");file.parentFile!!.mkdirs()
        file.appendText("${System.currentTimeMillis()} $message\n")
    }
    private fun get(path: String): JsonElement {
        client.newCall(Request.Builder().url("http://127.0.0.1:8765/v1/live$path").header("X-Client-Session",session).build()).execute().use { response ->
            assertTrue("HTTP ${response.code}",response.isSuccessful)
            return JsonParser.parseString(response.body!!.string()).asJsonObject.get("data")
        }
    }
    private fun clickTag(tag: String) {
        trace("click $tag")
        compose.onNodeWithTag("analysis_screen").performScrollToNode(hasTestTag(tag))
        val node=compose.onNodeWithTag(tag)
        if (runCatching { node.assertIsDisplayed() }.isFailure) node.performScrollTo()
        node.assertIsDisplayed().performSemanticsAction(SemanticsActions.OnClick) { it() }
    }
    private fun scrollTag(tag: String) {
        compose.onNodeWithTag("analysis_screen").performScrollToNode(hasTestTag(tag))
        compose.onNodeWithTag(tag).assertIsDisplayed()
    }
    private fun screenshot(name: String,dialog: Boolean=false) {
        val bitmap=(if (dialog) compose.onNode(isDialog()) else compose.onRoot()).captureToImage().asAndroidBitmap()
        val file=File(context.cacheDir,"price-media-device/$name.png");file.parentFile!!.mkdirs()
        file.outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG,100,it) }
    }
    private fun save(name: String,value: JsonObject) {
        val file=File(context.cacheDir,"price-media-device/$name.json");file.parentFile!!.mkdirs()
        file.writeText(GsonBuilder().setPrettyPrinting().create().toJson(value))
    }
    private fun copyTestLink(url: String) {
        require(url.startsWith("https://electronics.sony.com/"))
        compose.runOnUiThread { context.getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("公开商城真机验收输入",url)) }
    }
    private fun waitTask(id: String?=null,prior: Set<String> = emptySet(),revision: Int=1,oldRun: String?=null): JsonObject {
        var found: JsonObject?=null
        compose.waitUntil(150_000) {
            found=if (id!=null) get("/tasks/$id").asJsonObject else get("/tasks?limit=20").asJsonObject.getAsJsonArray("items")
                .map { it.asJsonObject }.firstOrNull { it.get("task_id").asString !in prior }
            found?.let { t -> t.get("revision").asInt>=revision && t.getAsJsonObject("active_run").get("run_id").asString!=oldRun && t.getAsJsonObject("active_run").get("state").asString !in listOf("queued","running") } ?: false
        }
        val t=found!!
        assertEquals(t.toString(),"succeeded",t.getAsJsonObject("active_run").get("state").asString)
        trace("backend ready ${t.get("task_id").asString} revision ${t.get("revision").asInt}")
        val snapshot="result:${t.get("latest_result_id").asString}"
        compose.waitUntil(20_000) { runCatching {
            compose.onNodeWithTag("analysis_screen").performScrollToNode(hasTestTag("analysis_result"))
            compose.onNodeWithTag("analysis_result").assertContentDescriptionEquals(snapshot)
        }.isSuccess }
        trace("result UI ready")
        return t
    }
    private fun waitReports(task: JsonObject): Pair<JsonObject,JsonObject> {
        val id=task.get("task_id").asString
        val prices=get("/tasks/$id/prices").asJsonObject
        val reviews=get("/tasks/$id/reviews").asJsonObject
        val run=task.getAsJsonObject("active_run").get("run_id").asString
        assertEquals(run,prices.get("run_id").asString);assertEquals(run,reviews.get("run_id").asString)
        clickTag("result_tab_3")
        scrollTag("prices_panel")
        compose.waitUntil(20_000) { compose.onAllNodesWithTag("prices_loading").fetchSemanticsNodes().isEmpty() && prices.getAsJsonArray("quotes").all { q -> compose.onAllNodesWithTag("price_quote_${q.asJsonObject.get("quote_key").asString}").fetchSemanticsNodes().isNotEmpty() } }
        return prices to reviews
    }
    @Before fun keepOwnAppAwake() {
        // Recreate after the Compose rule is installed; do not reuse a pre-instrumentation root.
        compose.activityRule.scenario.recreate()
        compose.activityRule.scenario.moveToState(androidx.lifecycle.Lifecycle.State.RESUMED)
        compose.runOnUiThread { compose.activity.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }
        trace("activity recreated/resumed")
    }
    @Test fun aRealPriceMediaImportFilterAndEvidence() {
        val prior=get("/tasks?limit=20").asJsonObject.getAsJsonArray("items").map { it.asJsonObject.get("task_id").asString }.toSet()
        copyTestLink(args.getString("first_url")!!);clickTag("paste_product_link"); clickTag("analyze_shared_product")
        val first=waitTask(prior=prior)
        copyTestLink(args.getString("second_url")!!);clickTag("add_comparison_product")
        val task=waitTask(first.get("task_id").asString,revision=first.get("revision").asInt+1)
        val (prices,reviews)=waitReports(task)
        assertEquals(2,prices.getAsJsonArray("quotes").size())
        assertTrue(reviews.getAsJsonArray("measurements").size()>=3)
        val quote=prices.getAsJsonArray("quotes")[0].asJsonObject
        assertEquals("USD",quote.get("currency").asString)
        val key=quote.get("quote_key").asString
        scrollTag("price_amount_$key")
        compose.onNodeWithTag("price_amount_$key").assertTextEquals("USD ${quote.get("amount").asString}")
        screenshot("real-price")
        clickTag("price_conditions_$key");screenshot("price-conditions")
        clickTag("price_evidence_$key")
        compose.waitUntil(15_000) { compose.onAllNodesWithText("资料类型：商城网页记录").fetchSemanticsNodes().isNotEmpty() }
        screenshot("price-evidence",dialog=true)
        compose.onNodeWithText("关闭").performSemanticsAction(SemanticsActions.OnClick) { it() }
        clickTag("result_tab_4")
        val records=reviews.getAsJsonArray("measurements").map { it.asJsonObject }
        val off=records.single { it.getAsJsonObject("evidence").get("metric_id").asString=="battery_runtime_anc_off" }
        val eid=off.getAsJsonObject("evidence").get("evidence_id").asString
        compose.waitUntil(20_000) { compose.onAllNodesWithTag("review_filter_off").fetchSemanticsNodes().isNotEmpty() }
        clickTag("review_filter_off")
        val minutes=off.getAsJsonObject("evidence").getAsJsonObject("value").get("value").asDouble.toLong()
        scrollTag("review_value_$eid");compose.onNodeWithTag("review_value_$eid").assertTextEquals("${minutes/60}小时${minutes%60}分")
        scrollTag("review_plot_$eid");screenshot("anc-off-measurement")
        clickTag("review_evidence_$eid")
        compose.waitUntil(15_000) { compose.onAllNodesWithText("资料类型：媒体报告").fetchSemanticsNodes().isNotEmpty() }
        screenshot("media-evidence",dialog=true)
        compose.onNodeWithText("关闭").performSemanticsAction(SemanticsActions.OnClick) { it() }
        clickTag("review_filter_all")
        val targetWithoutOff=records.first { it.getAsJsonObject("evidence").getAsJsonArray("conditions").any { c -> c.asJsonObject.get("key").asString=="sample_status" && c.asJsonObject.getAsJsonObject("value").get("value").asString=="pre-production sample" } }
            .getAsJsonArray("target_product_ids")[0].asString
        clickTag("review_product_$targetWithoutOff");clickTag("review_filter_off")
        scrollTag("reviews_filtered_empty");screenshot("missing-measurement")
        clickTag("review_product_all");clickTag("review_filter_all")
        save("journey",JsonObject().apply {
            addProperty("input_origin","instrumentation_public_link_clipboard");addProperty("fake_api",false)
            addProperty("task_id",task.get("task_id").asString);addProperty("revision",task.get("revision").asInt)
            add("prices",prices);add("reviews",reviews);addProperty("filters_and_evidence_verified",true)
        })
    }
    @Test fun bRefreshKeepsReportsOnTheCurrentRun() {
        val latest=get("/tasks?limit=1").asJsonObject.getAsJsonArray("items")[0].asJsonObject
        compose.waitUntil(20_000) { compose.onAllNodesWithTag("analysis_result").fetchSemanticsNodes().isNotEmpty() }
        val oldRun=latest.getAsJsonObject("active_run").get("run_id").asString
        val oldQuotes=get("/tasks/${latest.get("task_id").asString}/prices").asJsonObject.getAsJsonArray("quotes").size()
        val oldMeasurements=get("/tasks/${latest.get("task_id").asString}/reviews").asJsonObject.getAsJsonArray("measurements").size()
        assertTrue(oldQuotes>0 && oldMeasurements>0)
        clickTag("refresh_sources")
        val task=waitTask(latest.get("task_id").asString,oldRun=oldRun)
        val (prices,reviews)=waitReports(task)
        assertEquals(oldQuotes,prices.getAsJsonArray("quotes").size());assertEquals(oldMeasurements,reviews.getAsJsonArray("measurements").size())
        assertNotEquals(oldRun,prices.get("run_id").asString)
        save("refresh",JsonObject().apply { addProperty("old_run",oldRun);addProperty("new_run",prices.get("run_id").asString);addProperty("quote_count",prices.getAsJsonArray("quotes").size());addProperty("measurement_count",reviews.getAsJsonArray("measurements").size());addProperty("passed",true) })
        screenshot("refreshed-prices")
        clickTag("result_tab_4")
    }
}
