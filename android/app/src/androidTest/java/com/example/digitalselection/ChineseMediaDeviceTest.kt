package com.example.digitalselection

import android.app.Activity
import android.app.Instrumentation
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.graphics.Bitmap
import android.view.WindowManager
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
import java.util.concurrent.atomic.AtomicReference

@RunWith(AndroidJUnit4::class)
@FixMethodOrder(MethodSorters.NAME_ASCENDING)
class ChineseMediaDeviceTest {
    @get:Rule val compose=createAndroidComposeRule<MainActivity>()
    private val context get()=InstrumentationRegistry.getInstrumentation().targetContext
    private val args get()=InstrumentationRegistry.getArguments()
    private val session get()=context.getSharedPreferences("connection",0).getString("session",null)!!
    private val client=OkHttpClient.Builder().connectTimeout(5,TimeUnit.SECONDS).readTimeout(10,TimeUnit.SECONDS).build()
    private fun get(path: String): JsonElement {
        client.newCall(Request.Builder().url("http://127.0.0.1:8765/v1/live$path").header("X-Client-Session",session).build()).execute().use { r ->
            check(r.isSuccessful) { "HTTP ${r.code}" };return JsonParser.parseString(r.body!!.string()).asJsonObject.get("data")
        }
    }
    private fun click(tag: String) {
        compose.onNodeWithTag("analysis_screen").performScrollToNode(hasTestTag(tag))
        val n=compose.onNodeWithTag(tag);if (runCatching { n.assertIsDisplayed() }.isFailure) n.performScrollTo()
        n.assertIsDisplayed().performSemanticsAction(SemanticsActions.OnClick) { it() }
    }
    private fun scroll(tag: String) {
        compose.onNodeWithTag("analysis_screen").performScrollToNode(hasTestTag(tag));compose.onNodeWithTag(tag).assertIsDisplayed()
    }
    private fun copy(url: String) {
        require(url.startsWith("https://item.jd.com/") || url.startsWith("https://www.bilibili.com/video/"))
        compose.runOnUiThread { context.getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("公开中文来源验收",url)) }
    }
    private fun shot(name: String) {
        val b=compose.onRoot().captureToImage().asAndroidBitmap();val p=File(context.cacheDir,"chinese-media-device/$name.png");p.parentFile!!.mkdirs()
        p.outputStream().use { b.compress(Bitmap.CompressFormat.PNG,100,it) }
    }
    private fun save(name: String,value: JsonObject) {
        val p=File(context.cacheDir,"chinese-media-device/$name.json");p.parentFile!!.mkdirs();p.writeText(GsonBuilder().setPrettyPrinting().create().toJson(value))
    }
    private fun waitTask(id: String?=null,prior: Set<String> = emptySet(),revision: Int=1): JsonObject {
        var found: JsonObject?=null
        compose.waitUntil(150_000) {
            found=if(id!=null)get("/tasks/$id").asJsonObject else get("/tasks?limit=20").asJsonObject.getAsJsonArray("items").map { it.asJsonObject }.firstOrNull { it.get("task_id").asString !in prior }
            found?.let { it.get("revision").asInt>=revision && it.getAsJsonObject("active_run").get("state").asString !in listOf("queued","running") } ?: false
        }
        val t=found!!;assertEquals(t.toString(),"succeeded",t.getAsJsonObject("active_run").get("state").asString)
        compose.waitUntil(20_000) { runCatching {
            scroll("analysis_result");compose.onNodeWithTag("analysis_result").assertContentDescriptionEquals("result:${t.get("latest_result_id").asString}")
        }.isSuccess }
        return t
    }
    private fun begin(url: String): JsonObject {
        val prior=get("/tasks?limit=20").asJsonObject.getAsJsonArray("items").map { it.asJsonObject.get("task_id").asString }.toSet()
        copy(url);click("paste_product_link"); click("analyze_shared_product");return waitTask(prior=prior)
    }
    @Before fun resumedOwnActivity() {
        compose.activityRule.scenario.recreate();compose.activityRule.scenario.moveToState(androidx.lifecycle.Lifecycle.State.RESUMED)
        compose.runOnUiThread { compose.activity.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }
    }
    @Test fun aJdModelsShowGeekerwanRuntimeChargingAndRecordings() {
        val first=begin(args.getString("first_url")!!)
        copy(args.getString("second_url")!!);click("add_comparison_product")
        val task=waitTask(first.get("task_id").asString,revision=first.get("revision").asInt+1)
        val id=task.get("task_id").asString
        val reviews=get("/tasks/$id/reviews").asJsonObject;val videos=get("/tasks/$id/videos").asJsonObject
        val result=get("/tasks/$id/results/${task.get("latest_result_id").asString}").asJsonObject
        assertEquals(2,result.getAsJsonArray("alternatives").size())
        assertTrue(reviews.getAsJsonArray("measurements").size()>=4);assertTrue(videos.getAsJsonArray("videos").size()>=2)
        val runtime=reviews.getAsJsonArray("measurements").map { it.asJsonObject.getAsJsonObject("evidence") }.first { it.get("metric_id").asString=="battery_runtime_socpk_5" }
        click("result_tab_4")
        val eid=runtime.get("evidence_id").asString
        compose.waitUntil(20_000) { compose.onAllNodesWithTag("review_value_$eid").fetchSemanticsNodes().isNotEmpty() }
        scroll("review_plot_$eid");shot("geekerwan-runtime")
        click("result_tab_1");click("numeric_comparison_view")
        val curve=result.getAsJsonArray("blocks").map { it.asJsonObject }.first { it.get("type").asString=="series_chart" }
        for (c in result.getAsJsonArray("blocks").map { it.asJsonObject }.filter { it.get("type").asString=="series_chart" }) {
            val series=c.getAsJsonArray("series")[0].asJsonObject
            val alt=result.getAsJsonArray("alternatives").map { it.asJsonObject }.single { it.get("alternative_id").asString==series.get("alternative_id").asString }
            val pid=alt.getAsJsonArray("items")[0].asJsonObject.get("product_id").asString
            val duration=reviews.getAsJsonArray("measurements").map { it.asJsonObject }.single { it.getAsJsonObject("evidence").get("metric_id").asString=="charging_duration_full" && it.getAsJsonArray("target_product_ids").any { p -> p.asString==pid } }
                .getAsJsonObject("evidence").getAsJsonObject("value").get("value").asDouble
            assertEquals(duration,series.getAsJsonArray("points").last().asJsonObject.get("x").asDouble,1.0)
        }
        scroll("curve_plot_${curve.get("block_id").asString}");shot("charging-input-energy")
        assertEquals("Wh",curve.getAsJsonObject("y_axis").get("unit").asString)
        click("result_tab_4");click("review_videos_view")
        val bvid=videos.getAsJsonArray("videos")[0].asJsonObject.getAsJsonObject("video").get("bvid").asString
        compose.waitUntil(20_000) { compose.onAllNodesWithTag("video_record_$bvid").fetchSemanticsNodes().isNotEmpty() }
        scroll("video_record_$bvid");shot("geekerwan-recording")
        save("phone-journey",JsonObject().apply { addProperty("fake_api",false);addProperty("input_origin","instrumentation_public_link_clipboard");addProperty("task_id",id);add("reviews",reviews);add("videos",videos);addProperty("curve_count",result.getAsJsonArray("blocks").count { it.asJsonObject.get("type").asString=="series_chart" }) })
    }
    @Test fun bMediastormVideoKeepsAuthorAndOriginalLink() {
        val task=begin(args.getString("third_url")!!);val id=task.get("task_id").asString
        val report=get("/tasks/$id/videos").asJsonObject
        val video=report.getAsJsonArray("videos").map { it.asJsonObject }.single { it.getAsJsonObject("video").get("publisher")?.takeUnless { p -> p.isJsonNull }?.asString=="影视飓风" }
        val meta=video.getAsJsonObject("video");assertFalse(meta.get("measurement_extracted").asBoolean)
        assertEquals("946974",meta.get("uploader_id").asString)
        click("result_tab_4");click("review_videos_view")
        val bvid=meta.get("bvid").asString
        compose.waitUntil(20_000) { compose.onAllNodesWithTag("video_record_$bvid").fetchSemanticsNodes().isNotEmpty() }
        scroll("video_record_$bvid");shot("mediastorm-video")
        val emitted=AtomicReference<String?>();val instrumentation=InstrumentationRegistry.getInstrumentation()
        val monitor=object : Instrumentation.ActivityMonitor() {
            override fun onStartActivity(intent: Intent?): Instrumentation.ActivityResult? {
                if(intent?.action==Intent.ACTION_VIEW){emitted.set(intent.dataString);return Instrumentation.ActivityResult(Activity.RESULT_CANCELED,null)}
                return null
            }
        }
        instrumentation.addMonitor(monitor)
        try { click("open_video_$bvid");assertEquals(video.get("source_url").asString,emitted.get()) }
        finally { instrumentation.removeMonitor(monitor) }
        save("mediastorm-journey",JsonObject().apply { addProperty("fake_api",false);addProperty("task_id",id);add("videos",report);addProperty("original_video_uri_verified",true);addProperty("external_player_render_verified",false) })
    }
}
