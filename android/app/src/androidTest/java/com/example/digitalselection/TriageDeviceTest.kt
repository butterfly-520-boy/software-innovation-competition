package com.example.digitalselection

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.graphics.Bitmap
import android.view.WindowManager
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import okhttp3.OkHttpClient
import okhttp3.Request
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

@RunWith(AndroidJUnit4::class)
class TriageDeviceTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()
    private val context get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val client = OkHttpClient()
    private fun get(path: String): JsonObject {
        val session = context.getSharedPreferences("connection", 0).getString("session", null)!!
        val request = Request.Builder().url("http://127.0.0.1:8765/v1/live$path")
            .header("X-Client-Session", session).build()
        return client.newCall(request).execute().use {
            check(it.isSuccessful) { "HTTP ${it.code}" }
            JsonParser.parseString(it.body!!.string()).asJsonObject.getAsJsonObject("data")
        }
    }
    private fun show(tag: String): SemanticsNodeInteraction {
        val node = compose.onNodeWithTag(tag)
        if (compose.onAllNodesWithTag(tag).fetchSemanticsNodes().isEmpty()) {
            compose.onNodeWithTag("analysis_screen").performScrollToNode(hasTestTag(tag))
        }
        if (!node.isDisplayed()) node.performScrollTo()
        return node.assertIsDisplayed()
    }
    private fun click(tag: String) = show(tag).performSemanticsAction(SemanticsActions.OnClick) { it() }
    private fun copyPublicSource(id: String) {
        compose.runOnUiThread {
            (context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager)
                .setPrimaryClip(ClipData.newPlainText("公开规格验收链接", "https://support.apple.com/zh-cn/$id"))
        }
    }
    private fun snapshot(name: String) {
        output(name).outputStream().use {
            compose.onAllNodes(isRoot()).onLast().captureToImage().asAndroidBitmap().compress(Bitmap.CompressFormat.PNG, 100, it)
        }
    }
    private fun output(name: String) = File(context.cacheDir, "comparability-device/$name").apply { parentFile!!.mkdirs() }
    private fun latestTasks() = get("/tasks?limit=50").getAsJsonArray("items").map { it.asJsonObject }

    @Test fun comparesOfficialSpecsAndOpensEvidence() {
        verifyJourney("111831", "111829", "standard", "specs")
    }

    @Test fun prioritizesDifferentSystemVersions() {
        verifyJourney("121029", "125089", "conditions_differ", "conditions")
    }

    private fun verifyJourney(first: String, second: String, priority: String, name: String) {
        compose.runOnUiThread { compose.activity.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }
        val oldIds = latestTasks().map { it.get("task_id").asString }.toSet()
        copyPublicSource(first)
        click("paste_product_link"); click("analyze_shared_product")
        var task: JsonObject? = null
        compose.waitUntil(90_000) {
            task = latestTasks().firstOrNull { it.get("task_id").asString !in oldIds }
            task?.get("result_is_current")?.asBoolean == true
        }
        val taskId = task!!.get("task_id").asString
        val original = task!!.get("latest_result_id").asString
        compose.waitUntil(30_000) { runCatching { show("add_comparison_product"); true }.getOrDefault(false) }
        copyPublicSource(second)
        click("add_comparison_product")
        compose.waitUntil(90_000) {
            task = get("/tasks/$taskId")
            task!!.get("result_is_current").asBoolean && task!!.get("latest_result_id").asString != original
        }
        val resultId = task!!.get("latest_result_id").asString
        compose.waitUntil(30_000) { runCatching { show("analysis_result").assertContentDescriptionEquals("result:$resultId"); true }.getOrDefault(false) }
        val path = "/tasks/$taskId/results/$resultId/audit"
        val auditBefore = get(path)
        click("result_tab_1")
        click("evidence_audit_view")
        compose.waitUntil(30_000) { runCatching { show("triage_load"); true }.getOrDefault(false) }
        click("triage_load")
        compose.waitUntil(30_000) { runCatching { show("triage_results"); true }.getOrDefault(false) }
        val report = get("$path/triage")
        assertEquals(resultId, report.get("result_id").asString)
        assertTrue(report.get("model_id").asString.startsWith("linear_"))
        val leading = report.getAsJsonArray("items")[0].asJsonObject
        assertEquals(priority, leading.get("review_priority").asString)
        if (priority == "conditions_differ") {
            assertEquals("battery_runtime_socpk_5", leading.get("metric_id").asString)
            compose.onNodeWithText("优先核对：已知口径有差异").assertExists()
        }
        snapshot("$name-panel.png")
        click("triage_ref_0_0")
        compose.waitUntil(20_000) {
            compose.onAllNodesWithText("证据详情").fetchSemanticsNodes().isNotEmpty() &&
                compose.onAllNodesWithText("在浏览器查看原文").fetchSemanticsNodes().isNotEmpty()
        }
        snapshot("$name-evidence.png")
        assertEquals(auditBefore, get(path))
        output("$name-journey.json").writeText(report.toString())
    }
}
