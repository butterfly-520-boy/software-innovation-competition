package com.example.digitalselection

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.app.Activity
import android.app.Instrumentation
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

/** Real app UI -> USB reverse -> actual API/worker/MySQL/Redis. No injected API. */
@RunWith(AndroidJUnit4::class)
@FixMethodOrder(MethodSorters.NAME_ASCENDING)
class ProductComparisonDeviceTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()
    private val context get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val args get() = InstrumentationRegistry.getArguments()
    private val client = OkHttpClient.Builder().connectTimeout(5, TimeUnit.SECONDS).readTimeout(8, TimeUnit.SECONDS).build()
    private val session get() = context.getSharedPreferences("connection", 0).getString("session", null)!!
    private fun get(path: String): JsonElement {
        val request = Request.Builder().url("http://127.0.0.1:8765/v1/live$path").header("X-Client-Session", session).build()
        client.newCall(request).execute().use { response ->
            check(response.isSuccessful) { "HTTP ${response.code}" }
            return JsonParser.parseString(response.body!!.string()).asJsonObject.get("data")
        }
    }
    private fun scroll(matcher: SemanticsMatcher) = compose.onNodeWithTag("analysis_screen").performScrollToNode(matcher)
    private fun clickTag(tag: String) {
        scroll(hasTestTag(tag))
        compose.onNodeWithTag(tag).assertIsDisplayed().performSemanticsAction(SemanticsActions.OnClick) { it() }
    }
    private fun clickText(text: String) {
        val node = compose.onNodeWithText(text)
        if (runCatching { node.assertIsDisplayed() }.isFailure) node.performScrollTo()
        node.assertIsDisplayed().performSemanticsAction(SemanticsActions.OnClick) { it() }
    }
    private fun copyPublicTestLink(url: String) {
        require(url.startsWith("https://item.jd.com/"))
        compose.runOnUiThread { context.getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("公开商品验收输入", url)) }
    }
    private fun screenshot(name: String, dialog: Boolean = false) {
        compose.runOnIdle { assertTrue("App must be resumed for visual verification", compose.activity.lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)) }
        val image = (if (dialog) compose.onNode(isDialog()) else compose.onRoot()).captureToImage().asAndroidBitmap()
        val file = File(context.cacheDir, "comparison-device/$name.png");file.parentFile!!.mkdirs()
        file.outputStream().use { image.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }
    private fun save(name: String, value: JsonObject) {
        val file = File(context.cacheDir, "comparison-device/$name.json");file.parentFile!!.mkdirs()
        file.writeText(GsonBuilder().setPrettyPrinting().create().toJson(value))
    }
    private fun waitTask(id: String? = null, prior: Set<String> = emptySet(), revision: Int = 1): JsonObject {
        var found: JsonObject? = null
        compose.waitUntil(100_000) {
            val task = if (id != null) get("/tasks/$id").asJsonObject else get("/tasks?limit=20").asJsonObject.getAsJsonArray("items")
                .map { it.asJsonObject }.firstOrNull { it.get("task_id").asString !in prior }
            found = task
            task != null && task.get("revision").asInt >= revision && task.getAsJsonObject("active_run").get("state").asString !in listOf("queued", "running")
        }
        val task = found!!
        assertEquals(task.toString(), "succeeded", task.getAsJsonObject("active_run").get("state").asString)
        compose.waitUntil(20_000) { compose.onAllNodesWithText("第${task.get("revision").asInt}版", substring = true).fetchSemanticsNodes().isNotEmpty() }
        return task
    }
    private fun result(task: JsonObject) = get("/tasks/${task.get("task_id").asString}/results/${task.get("latest_result_id").asString}").asJsonObject
    private fun beginAndAdd(first: String, second: String): Pair<JsonObject, JsonObject> {
        val prior = get("/tasks?limit=20").asJsonObject.getAsJsonArray("items").map { it.asJsonObject.get("task_id").asString }.toSet()
        copyPublicTestLink(first);clickTag("paste_product_link"); clickTag("analyze_shared_product")
        val one = waitTask(prior = prior)
        assertEquals(1, result(one).getAsJsonArray("alternatives").size())
        copyPublicTestLink(second);clickTag("add_comparison_product")
        val two = waitTask(one.get("task_id").asString, revision = one.get("revision").asInt + 1)
        assertEquals(one.get("task_id").asString, two.get("task_id").asString)
        val response = result(two)
        assertEquals(2, response.getAsJsonArray("alternatives").size())
        return two to response
    }
    @Before fun keepOwnWindowAwake() {
        compose.runOnUiThread { compose.activity.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }
    }
    @Test fun aDifferentCapacitiesStaySeparate() {
        val (task, response) = beginAndAdd(args.getString("first_url")!!, args.getString("capacity_url")!!)
        val matrix = response.getAsJsonArray("blocks").map { it.asJsonObject }.single { it.get("type").asString == "capability_matrix" }
        val storage = matrix.getAsJsonArray("rows").map { it.asJsonObject }.single { it.get("capability_id").asString == "storage_gb" }
        assertEquals(setOf("256", "512"), storage.getAsJsonArray("cells").map { it.asJsonObject.getAsJsonObject("value").get("value").asString }.toSet())
        val pids = response.getAsJsonArray("alternatives").map { it.asJsonObject.getAsJsonArray("items")[0].asJsonObject.get("product_id").asString }
        assertEquals(2, pids.toSet().size)
        val associations = get("/tasks/${task.get("task_id").asString}/associations").asJsonArray
        assertTrue(associations.all { it.asJsonObject.get("decision").asString == "model_reference" })
        clickTag("result_tab_1");clickTag("identity_comparison_view")
        scroll(hasText("存储容量/GB"));compose.onNodeWithText("存储容量/GB").assertIsDisplayed()
        compose.onNodeWithText("256").assertExists();compose.onNodeWithText("512").assertExists()
        screenshot("capacity-difference")
        save("capacity-report", JsonObject().apply {
            addProperty("test_input_origin", "instrumentation_public_link_clipboard")
            addProperty("task_id", task.get("task_id").asString);addProperty("revision", task.get("revision").asInt)
            add("capacities", JsonArray().apply { add("256");add("512") });add("associations", associations)
            add("labels", JsonArray().apply { response.getAsJsonArray("alternatives").forEach { add(it.asJsonObject.get("label").asString) } })
        })
        val labels = response.getAsJsonArray("alternatives").map { it.asJsonObject.get("label").asString }
        assertEquals("Different capacities must be distinguishable in chart/row labels", 2, labels.toSet().size)
    }
    @Test fun bRealComparisonShowsNumbersConfigurationAndEvidence() {
        val (task, response) = beginAndAdd(args.getString("first_url")!!, args.getString("second_url")!!)
        val weight = response.getAsJsonArray("blocks").map { it.asJsonObject }.single { it.get("metric_id")?.asString == "carry_weight" }
        assertEquals("comparable", weight.get("comparability").asString)
        val first = weight.getAsJsonArray("data")[0].asJsonObject
        val tag = "metric_carry_weight_${first.get("alternative_id").asString}"
        clickTag("result_tab_1");clickTag("numeric_comparison_view");scroll(hasTestTag(tag))
        compose.onNodeWithTag(tag).assertIsDisplayed();screenshot("numeric-comparison")
        compose.onNodeWithTag(tag).performSemanticsAction(SemanticsActions.OnClick) { it() }
        val ref = first.getAsJsonObject("basis").getAsJsonArray("refs")[0].asJsonObject
        val evidence = get("/tasks/${task.get("task_id").asString}/evidence/${ref.get("evidence_id").asString}?version=1").asJsonObject
        val title = evidence.getAsJsonObject("source").get("title").asString
        compose.waitUntil(20_000) { compose.onAllNodesWithText("$title · v1").fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithText("证据详情").assertIsDisplayed();screenshot("evidence-detail", dialog = true)
        val sourceUrl = evidence.getAsJsonObject("source").get("url").asString
        assertTrue(sourceUrl.startsWith("https://support.apple.com/"))
        val emitted = java.util.concurrent.atomic.AtomicReference<String?>()
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val monitor = object : Instrumentation.ActivityMonitor() {
            override fun onStartActivity(intent: Intent?): Instrumentation.ActivityResult? {
                if (intent?.action == Intent.ACTION_VIEW) {
                    emitted.set(intent.dataString)
                    return Instrumentation.ActivityResult(Activity.RESULT_CANCELED, null)
                }
                return null
            }
        }
        instrumentation.addMonitor(monitor)
        try { clickText("在浏览器查看原文");assertEquals(sourceUrl, emitted.get()) }
        finally { instrumentation.removeMonitor(monitor) }
        clickText("关闭")
        clickTag("identity_comparison_view");scroll(hasText("规范型号"));screenshot("configuration-differences")
        clickTag("result_tab_2");scroll(hasText("自动补充的官方资料"));screenshot("official-source-list")
        save("comparison-report", JsonObject().apply {
            addProperty("test_input_origin", "instrumentation_public_link_clipboard")
            addProperty("task_id", task.get("task_id").asString);addProperty("revision", task.get("revision").asInt)
            addProperty("candidate_count", 2);add("weight_data", weight.getAsJsonArray("data"))
            addProperty("evidence_url", sourceUrl);addProperty("original_link_dispatched", true)
            addProperty("navigation_verified_by_intent_monitor", true);addProperty("browser_render_verified_in_this_test", false);addProperty("fake_api", false)
        })
    }
}
