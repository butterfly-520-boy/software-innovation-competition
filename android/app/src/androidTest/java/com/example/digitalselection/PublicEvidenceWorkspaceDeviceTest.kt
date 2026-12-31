package com.example.digitalselection

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.graphics.Bitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.espresso.Espresso.closeSoftKeyboard
import androidx.test.platform.app.InstrumentationRegistry
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import okhttp3.OkHttpClient
import okhttp3.Request
import org.junit.*
import org.junit.Assert.*
import org.junit.runners.MethodSorters
import java.io.File
import java.util.concurrent.TimeUnit

/** Full real MainActivity + loopback API/worker; network bodies are registered public snapshots. */
@FixMethodOrder(MethodSorters.NAME_ASCENDING)
class PublicEvidenceWorkspaceDeviceTest {
    @get:Rule val compose=createAndroidComposeRule<MainActivity>()
    private val inst get()=InstrumentationRegistry.getInstrumentation()
    private val context get()=inst.targetContext
    private val client=OkHttpClient.Builder().connectTimeout(3,TimeUnit.SECONDS).readTimeout(10,TimeUnit.SECONDS).build()
    private fun get(path:String):JsonObject {
        val session=context.getSharedPreferences("connection",0).getString("session",null)!!
        return client.newCall(Request.Builder().url("http://127.0.0.1:8765/v1/live$path")
            .header("X-Client-Session",session).build()).execute().use {
            check(it.isSuccessful){"HTTP ${it.code} $path"}
            JsonParser.parseString(it.body!!.string()).asJsonObject.getAsJsonObject("data")
        }
    }
    private fun history()=get("/tasks?limit=50").getAsJsonArray("items").map{it.asJsonObject}
    private fun copy(url:String) = compose.runOnUiThread {
        (context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager)
            .setPrimaryClip(ClipData.newPlainText("公开资料测试链接",url))
    }
    private fun show(tag:String):SemanticsNodeInteraction {
        val node=compose.onNodeWithTag(tag)
        if(compose.onAllNodesWithTag(tag).fetchSemanticsNodes().isEmpty())
            compose.onNodeWithTag("analysis_screen").performScrollToNode(hasTestTag(tag))
        if(!node.isDisplayed()) node.performScrollTo()
        return node.assertIsDisplayed()
    }
    private fun tap(tag:String)=show(tag).performClick()
    private fun gridShow(tag:String):SemanticsNodeInteraction {
        val node=compose.onNodeWithTag(tag)
        if(compose.onAllNodesWithTag(tag).fetchSemanticsNodes().isEmpty())
            compose.onNodeWithTag("live_catalog").performScrollToNode(hasTestTag(tag))
        if(!node.isDisplayed())node.performScrollTo()
        return node.assertIsDisplayed()
    }
    private fun products(page:JsonObject)=page.getAsJsonArray("categories")
        .flatMap{cat->cat.asJsonObject.getAsJsonArray("products").map{it.asJsonObject}}
    private fun nav(tag:String) {
        val node=compose.onNodeWithTag(tag)
        if(!node.isDisplayed())node.performScrollTo()
        node.assertIsDisplayed().performClick()
    }
    private fun output(name:String)=File(context.cacheDir,"qa025-app/$name").apply{parentFile!!.mkdirs()}
    private fun shot(name:String) {
        val bitmap=inst.uiAutomation.takeScreenshot() ?: error("no isolated emulator screen")
        output("$name.png").outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG,100,it) }
    }
    private fun waitCurrent(tid:String?=null,previous:Set<String> = emptySet(),old:String?=null):JsonObject {
        var task:JsonObject?=null
        compose.waitUntil(90_000) {
            task=runCatching { tid?.let { get("/tasks/$it") } ?: history().firstOrNull { it["task_id"].asString !in previous } }.getOrNull()
            val resultId=task?.get("latest_result_id")?.takeUnless { it.isJsonNull }?.asString
            task?.get("result_is_current")?.asBoolean==true && !resultId.isNullOrBlank() && resultId!=old
        }
        return task!!
    }
    @Test fun aRealPublicImportCompareAgentFollowUpAndCurveEvidence() {
        nav("workspace_shop")
        val previous=history().map{it["task_id"].asString}.toSet()
        nav("workspace_picks")
        if(runCatching{show("paste_product_link")}.isFailure)tap("open_manual_sources")
        copy("https://www.oppo.com/cn/smartphones/series-find-x/find-x9/specs/")
        tap("paste_product_link");tap("analyze_shared_product")
        val first=waitCurrent(previous=previous)
        val tid=first["task_id"].asString
        nav("workspace_compare")
        compose.waitUntil(30_000) { runCatching { show("analysis_result").assertContentDescriptionEquals("result:${first["latest_result_id"].asString}");true }.getOrDefault(false) }
        copy("https://www.vivo.com.cn/vivo/param/X300")
        tap("add_comparison_product")
        var task=waitCurrent(tid,old=first["latest_result_id"].asString)
        var rid=task["latest_result_id"].asString
        compose.waitUntil(30_000){runCatching{show("analysis_result").assertContentDescriptionEquals("result:$rid");true}.getOrDefault(false)}
        val result=get("/tasks/$tid/results/$rid")
        assertEquals(2,result.getAsJsonArray("alternatives").size())
        shot("02-two-products")
        show("configuration_grid").performScrollTo()
        compose.onNodeWithText("内存与存储").assertExists()
        shot("02b-memory-storage")
        compose.waitUntil(30_000){runCatching{show("shopping_goal").assertIsEnabled();true}.getOrDefault(false)}
        show("shopping_goal").performTextReplacement("优先GPU能效")
        closeSoftKeyboard()
        compose.waitUntil(20_000){runCatching{show("start_shopping_agent").assertIsEnabled();true}.getOrDefault(false)}
        tap("start_shopping_agent")
        compose.waitUntil(90_000){runCatching{show("shopping_summary");true}.getOrDefault(false)}
        val firstJob=get("/tasks/$tid/agents/latest")
        assertEquals(0,firstJob.getAsJsonObject("usage")["model_calls"].asInt)
        assertTrue(firstJob.getAsJsonObject("shopping").getAsJsonObject("intent")["priorities"].asJsonArray.any{it.asString=="gpu_efficiency"})
        shot("03-agent")
        compose.waitUntil(20_000){runCatching{show("shopping_next_turn").assertIsEnabled();true}.getOrDefault(false)}
        show("shopping_next_turn").performTextReplacement("优先CPU能效")
        closeSoftKeyboard();tap("shopping_continue")
        compose.waitUntil(90_000){ runCatching { show("shopping_turn_transition");true }.getOrDefault(false) }
        val second=get("/tasks/$tid/agents/latest")
        assertEquals(0,second.getAsJsonObject("usage")["model_calls"].asInt)
        assertEquals(firstJob["job_id"].asString,second["previous_job_id"].asString)
        assertTrue(second.getAsJsonObject("continuation").getAsJsonArray("changes").size()>0)
        shot("04-agent-turn")
        // 39/S05–S06: prove the actual decision fact, not an unrelated chart, opens its own evidence.
        val decision=second.getAsJsonObject("shopping")
        assertEquals(rid,decision["result_id"].asString)
        val chosen=decision.getAsJsonArray("rows").map{it.asJsonObject}.first{row->
            row.getAsJsonArray("facts").size()>0
        }
        val aid=chosen["alternative_id"].asString
        val fact=chosen.getAsJsonArray("facts")[0].asJsonObject
        val references=fact.getAsJsonArray("evidence_refs").map{it.asJsonObject}
        assertTrue(references.isNotEmpty())
        show("shopping_row_$aid").performScrollTo().assertIsEnabled().performClick()
        val factTag="shopping_fact_${aid}_0"
        show(factTag).performScrollTo().assertHasClickAction().assertTextContains(fact["display"].asString,substring=true)
        shot("04b-agent-fact")
        for((index,ref) in references.withIndex()) {
            val version=ref["version"].asInt
            val evidenceId=ref["evidence_id"].asString
            val detail=get("/tasks/$tid/evidence/$evidenceId?version=$version")
            val title=detail.getAsJsonObject("source")["title"].asString+" · v"+version
            show(factTag).performScrollTo().performClick()
            if(references.size>1){
                compose.onNodeWithText("选择核查记录").assertExists()
                compose.onNodeWithText("证据 ${index+1} · 版本 $version").performClick()
            }
            compose.waitUntil(35_000){compose.onAllNodesWithText(title).fetchSemanticsNodes().isNotEmpty()}
            compose.onNodeWithText(title).assertExists()
            shot("04c-agent-evidence-${index+1}")
            compose.onNodeWithText("关闭").performClick()
        }
        task=waitCurrent(tid);rid=task["latest_result_id"].asString
        val latest=get("/tasks/$tid/results/$rid")
        compose.waitUntil(30_000){runCatching{show("analysis_result").assertContentDescriptionEquals("result:$rid");true}.getOrDefault(false)}
        val block=latest.getAsJsonArray("blocks").map{it.asJsonObject}.first{
            if(it["type"].asString!="series_chart" || !it["metric_id"].asString.startsWith("soc_efficiency_"))false
            else it.getAsJsonArray("series")[0].asJsonObject.let { line ->
                line.getAsJsonArray("points").map { v -> v.asJsonObject["x"].asDouble }.distinct().size>=7 &&
                    line.getAsJsonObject("basis").getAsJsonArray("refs").size()==1
            }
        }
        val bid=block["block_id"].asString
        // 39/S04: use the current task's actual condition/coverage report.
        nav("result_tab_1")
        tap("evidence_audit_view")
        val audit=get("/tasks/$tid/results/$rid/audit")
        assertEquals(rid,audit["result_id"].asString)
        compose.waitUntil(30_000){runCatching{show("audit_filter_reference_only");true}.getOrDefault(false)}
        show("audit_filter_reference_only").performScrollTo().performClick()
        show("audit_page_count").assertTextContains("组",substring=true)
        shot("04d-audit-reference")
        show("audit_filter_missing").performScrollTo().performClick()
        show("audit_page_count").assertTextContains("组",substring=true)
        shot("04e-audit-missing")
        nav("result_tab_0")
        tap("open_chip_efficiency")
        tap("curve_table_$bid")
        show("curve_table_note_$bid").assertTextContains("不插值",substring=true)
        shot("05-curve-table")
        show("curve_page_next_$bid").assertIsEnabled().performClick()
        val ref=block.getAsJsonArray("series")[0].asJsonObject.getAsJsonObject("basis").getAsJsonArray("refs")[0].asJsonObject
        val evidence=get("/tasks/$tid/evidence/${ref["evidence_id"].asString}?version=${ref["version"].asInt}")
        val evidenceTitle=evidence.getAsJsonObject("source")["title"].asString+" · v"+ref["version"].asInt
        val evidenceButton=show("curve_table_evidence_${bid}_1_0_0").performScrollTo().assertIsEnabled().assertHasClickAction()
        try {
            shot("05b-evidence-button")
            evidenceButton.performClick()
            compose.waitUntil(10_000){compose.onAllNodesWithText("证据详情").fetchSemanticsNodes().isNotEmpty()}
            compose.waitUntil(35_000){compose.onAllNodesWithText(evidenceTitle).fetchSemanticsNodes().isNotEmpty()}
        } catch(error:Throwable) {
            runCatching { shot("curve-evidence-failure") }
            output("curve-evidence-failure-tree.txt").writeText(compose.onRoot().printToString())
            throw error
        }
        compose.onNodeWithText(evidenceTitle).assertExists()
        shot("06-original-evidence")
        compose.onNodeWithText("关闭").performClick()
        tap("curve_view_$bid")
        show("curve_plot_$bid")
        tap("curve_point_next_$bid")
        shot("07-curve-point")
        // Distinct report surfaces remain reachable without conflating their evidence.
        nav("result_tab_2")
        shot("08-sources")
        nav("result_tab_3")
        show("prices_panel")
        val prices=get("/tasks/$tid/prices")
        if(prices.getAsJsonArray("quotes").size()==0){
            compose.waitUntil(25_000){runCatching{
                if(compose.onAllNodesWithTag("prices_empty").fetchSemanticsNodes().isEmpty())
                    compose.onNodeWithTag("analysis_screen").performScrollToNode(hasTestTag("prices_empty"))
                compose.onAllNodesWithTag("prices_empty").onFirst().assertIsDisplayed();true
            }.getOrDefault(false)}
        }
        shot("09-prices")
        nav("result_tab_4")
        show("review_navigation")
        val reviews=get("/tasks/$tid/reviews").getAsJsonArray("measurements")
        assertTrue("Public same-model whole-device measurements are expected",reviews.size()>0)
        val eid=reviews[0].asJsonObject.getAsJsonObject("evidence")["evidence_id"].asString
        compose.waitUntil(25_000){runCatching{show("review_value_$eid");true}.getOrDefault(false)}
        shot("10-reviews")
        tap("review_evidence_$eid")
        compose.waitUntil(25_000){compose.onAllNodesWithText("核查状态：",substring=true).fetchSemanticsNodes().isNotEmpty()}
        shot("11-review-evidence")
        compose.onNodeWithText("关闭").performClick()
        output("journey.json").writeText(JsonObject().apply{
            addProperty("method","actual isolated AOSP emulator, actual API/worker/queue, receipt-verified public snapshot replay")
            addProperty("task_id",tid);addProperty("result_id",rid);addProperty("alternatives",2)
            addProperty("agent_parent_matched",true);addProperty("curve_evidence_opened",true)
            addProperty("agent_fact_evidence_versions_opened",references.size)
            addProperty("audit_result_matched",true)
            audit.getAsJsonArray("groups").firstOrNull()?.asJsonObject?.let{group->
                addProperty("audit_group_id",group["group_id"].asString)
                addProperty("audit_group_title",group["title"].asString)
            }
            addProperty("real_model_invocation",false);addProperty("physical_device",false)
        }.toString())
    }
    @Test fun bPublicShelfPaginationSearchAndSelection() {
        nav("workspace_shop")
        val firstPage=get("/storefront?page=1")
        val initial=products(firstPage)
        assertTrue(initial.isNotEmpty())
        val known=initial.first()
        val sku=known["sku"].asString
        compose.waitUntil(35_000){runCatching{gridShow("catalog_item_$sku");true}.getOrDefault(false)}
        shot("01-home")
        val next=firstPage["next_page"].asInt
        assertEquals(2,next)
        val before=initial.map{it["sku"].asString}.toSet()
        val additional=products(get("/storefront?page=$next")).first{it["sku"].asString !in before}
        val nextSku=additional["sku"].asString
        val pagination=gridShow("catalog_next_page").performScrollTo().assertIsEnabled().assertHasClickAction()
        pagination.performClick()
        // Await a completed fetch before searching, so a canceled viewport transition cannot masquerade as success.
        compose.waitUntil(45_000) {
            compose.onAllNodesWithText("读取第 2 页",substring=true).fetchSemanticsNodes().isEmpty() &&
                (compose.onAllNodesWithTag("catalog_retry_page").fetchSemanticsNodes().isNotEmpty() ||
                    runCatching { gridShow("catalog_next_page").assertIsEnabled();true }.getOrDefault(false))
        }
        if(compose.onAllNodesWithTag("catalog_retry_page").fetchSemanticsNodes().isNotEmpty()) {
            shot("shelf-retry-before-search")
            gridShow("catalog_retry_page").performScrollTo().assertIsEnabled().performClick()
        }
        // Return to search and verify the exact new SKU; this avoids walking >40 image-loading tiles.
        gridShow("catalog_search").performScrollTo().performTextReplacement(nextSku)
        closeSoftKeyboard()
        try {
            compose.waitUntil(30_000){runCatching{gridShow("preview_$nextSku");true}.getOrDefault(false)}
        } catch(error:Throwable) {
            runCatching{shot("shelf-page-two-failure")}
            output("shelf-failure-tree.txt").writeText(compose.onRoot().printToString())
            throw error
        }
        shot("01b-page-two-search")
        val previous=history()
        val existing=previous.firstOrNull{it.get("result_is_current").asBoolean}
        val id=existing?.get("task_id")?.asString
        gridShow("preview_$nextSku").performClick()
        val task=waitCurrent(id,previous.map{it["task_id"].asString}.toSet(),existing?.get("latest_result_id")?.asString)
        assertTrue(task.getAsJsonArray("inputs").any { v ->
            v.asJsonObject.getAsJsonObject("payload")?.get("url")?.asString==additional["url"].asString
        })
        shot("12-shelf-selected")
        output("shelf-journey.json").writeText(JsonObject().apply{
            addProperty("public_rank_pages_loaded",2);addProperty("page_two_search_sku",nextSku)
            addProperty("selected_url",additional["url"].asString);addProperty("task_id",task["task_id"].asString)
            addProperty("source_receipt_verified",true);addProperty("physical_device",false)
        }.toString())
    }
}
