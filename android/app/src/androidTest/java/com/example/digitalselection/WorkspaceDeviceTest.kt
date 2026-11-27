package com.example.digitalselection

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.graphics.Bitmap
import android.view.WindowManager
import android.view.inputmethod.InputMethodManager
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
class WorkspaceDeviceTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()
    private val context get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val client = OkHttpClient()

    private fun get(path: String): JsonObject {
        val session = context.getSharedPreferences("connection", 0).getString("session", null)!!
        val request = Request.Builder().url("http://127.0.0.1:8765/v1/live$path")
            .header("X-Client-Session", session).build()
        return client.newCall(request).execute().use { response ->
            check(response.isSuccessful) { "HTTP ${response.code} for $path" }
            JsonParser.parseString(response.body!!.string()).asJsonObject.getAsJsonObject("data")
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

    private fun tap(tag: String) = show(tag).performSemanticsAction(SemanticsActions.OnClick) { it() }
    private fun nav(tag: String) = compose.onNodeWithTag(tag).assertIsDisplayed().performClick()

    private fun prepare() {
        compose.runOnUiThread { compose.activity.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }
        nav("workspace_shop")
    }

    private fun copySource(id: String) {
        compose.runOnUiThread {
            (context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager)
                .setPrimaryClip(ClipData.newPlainText("公开规格验收链接", "https://support.apple.com/zh-cn/$id"))
        }
    }

    private fun output(name: String) = File(context.cacheDir, "workspace-device/$name").apply { parentFile!!.mkdirs() }

    private fun snapshot(name: String) {
        output(name).outputStream().use {
            val image = compose.onAllNodes(isRoot()).onLast().captureToImage().asAndroidBitmap()
            image.compress(Bitmap.CompressFormat.PNG, 100, it)
        }
    }

    private fun history() = get("/tasks?limit=30").getAsJsonArray("items").map { it.asJsonObject }

    private fun comparePhones(): JsonObject {
        val previous = history().map { it.get("task_id").asString }.toSet()
        snapshot("shop.png")
        copySource("121029")
        tap("paste_product_link"); tap("analyze_shared_product")
        var task: JsonObject? = null
        compose.waitUntil(90_000) {
            task = history().firstOrNull { it.get("task_id").asString !in previous }
            task?.get("result_is_current")?.asBoolean == true
        }
        val id = task!!.get("task_id").asString
        val first = task!!.get("latest_result_id").asString
        compose.waitUntil(30_000) {
            runCatching { compose.onNodeWithTag("workspace_compare").assertIsSelected(); true }.getOrDefault(false)
        }
        copySource("125089")
        tap("add_comparison_product")
        compose.waitUntil(90_000) {
            task = get("/tasks/$id")
            task!!.get("result_is_current").asBoolean && task!!.get("latest_result_id").asString != first
        }
        return task!!
    }

    @Test fun comparesInFocusedTabsAndCanTraceEvidence() {
        prepare()
        val task = comparePhones()
        val id = task.get("task_id").asString
        val result = task.get("latest_result_id").asString
        compose.waitUntil(30_000) {
            runCatching { show("analysis_result").assertContentDescriptionEquals("result:$result"); true }.getOrDefault(false)
        }
        snapshot("overview.png")
        compose.onNodeWithTag("agent_panel").assertDoesNotExist()
        tap("overview_prices")
        show("prices_panel")
        compose.onNodeWithTag("result_tab_3").assertIsSelected()
        nav("result_tab_4")
        show("review_navigation")
        tap("review_videos_view")
        nav("result_tab_1")
        tap("evidence_audit_view")
        val path = "/tasks/$id/results/$result/audit"
        val audit = get(path)
        tap("triage_load")
        compose.waitUntil(20_000) { runCatching { show("triage_results"); true }.getOrDefault(false) }
        val report = get("$path/triage")
        assertTrue(report.getAsJsonArray("items").size() > 0)
        compose.onNodeWithTag("workspace_result_tabs").assertIsDisplayed()
        snapshot("audit.png")
        tap("triage_ref_0_0")
        compose.waitUntil(20_000) {
            compose.onAllNodesWithText("在浏览器查看原文").fetchSemanticsNodes().isNotEmpty()
        }
        snapshot("evidence.png")
        compose.onNodeWithText("关闭").performClick()
        assertEquals(audit, get(path))
        nav("workspace_shop")
        tap("workspace_recent")
        compose.onNodeWithTag("result_tab_1").assertIsSelected()
        show("triage_results")
        output("live-journey.json").writeText(report.toString())
    }

    @Test fun keepsAgentDraftAndOpensLocalArchive() {
        prepare()
        compose.waitUntil(25_000) {
            runCatching { show("workspace_recent"); true }.getOrDefault(false)
        }
        nav("workspace_tools")
        val draft = "关注长时间录像的测试条件"
        show("agent_goal").performTextReplacement(draft)
        compose.runOnUiThread {
            val keyboard = context.getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager
            keyboard.hideSoftInputFromWindow(compose.activity.window.decorView.windowToken, 0)
        }
        nav("workspace_compare")
        nav("workspace_tools")
        show("agent_goal").assertTextContains(draft)
        snapshot("tools.png")
        tap("open_phone_offline")
        compose.onNodeWithTag("offline_screen").assertIsDisplayed()
        compose.waitUntil(15_000) {
            runCatching {
                compose.onNodeWithTag("offline_screen").performScrollToNode(hasText("已选中", substring = true))
                compose.onAllNodesWithText("已选中", substring = true).fetchSemanticsNodes().isNotEmpty()
            }.getOrDefault(false)
        }
        snapshot("offline.png")
        compose.onNodeWithTag("offline_screen").performScrollToNode(hasText("返回", substring = false))
        compose.onNodeWithText("返回", substring = false).performClick()
        compose.onNodeWithTag("workspace_tools").assertIsSelected()
        output("tools-journey.json").writeText("""{"agent_draft_preserved":true,"offline_archive_opened":true,"tools_returned":true}""")
    }
}
