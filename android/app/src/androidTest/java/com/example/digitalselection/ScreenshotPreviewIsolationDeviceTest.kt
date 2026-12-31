package com.example.digitalselection

import android.app.Activity
import android.app.Instrumentation
import android.content.Intent
import android.graphics.Bitmap
import androidx.core.content.FileProvider
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import okhttp3.OkHttpClient
import okhttp3.Request
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.util.concurrent.TimeUnit

/** Synthetic project test image; actual upload/OCR/preview API and emulator rendering. */
class ScreenshotPreviewIsolationDeviceTest {
    @get:Rule val compose=createAndroidComposeRule<MainActivity>()
    private val inst get()=InstrumentationRegistry.getInstrumentation()
    private val context get()=inst.targetContext
    private val client=OkHttpClient.Builder().readTimeout(15,TimeUnit.SECONDS).build()
    private fun get(path:String):JsonObject {
        val session=context.getSharedPreferences("connection",0).getString("session",null)!!
        return client.newCall(Request.Builder().url("http://127.0.0.1:8765/v1/live$path")
            .header("X-Client-Session",session).build()).execute().use{
            check(it.isSuccessful){"HTTP ${it.code}"}
            JsonParser.parseString(it.body!!.string()).asJsonObject.getAsJsonObject("data")
        }
    }
    private fun show(tag:String):SemanticsNodeInteraction {
        val node=compose.onNodeWithTag(tag)
        if(compose.onAllNodesWithTag(tag).fetchSemanticsNodes().isEmpty())
            compose.onNodeWithTag("analysis_screen").performScrollToNode(hasTestTag(tag))
        if(!node.isDisplayed())node.performScrollTo()
        return node.assertIsDisplayed()
    }
    private fun latest()=get("/tasks?limit=1").getAsJsonArray("items")[0].asJsonObject
    private fun assets(task:JsonObject)=task.getAsJsonArray("source_documents").mapNotNull{
        it.asJsonObject.get("asset_id")?.takeUnless{v->v.isJsonNull}?.asString}.toSet()
    @Test fun publicTaskSyntheticScreenshotPreviewLoadsAsynchronouslyAndIsNotAutomaticallyPrice() {
        // The preceding public-evidence journey creates this isolated guest's task.
        compose.waitUntil(30_000) { runCatching { latest();true }.getOrDefault(false) }
        val before=latest();val tid=before["task_id"].asString;val oldAssets=assets(before)
        compose.onNodeWithTag("workspace_picks").performClick()
        if(runCatching{show("upload_screenshot")}.isFailure)show("open_manual_sources").performClick()
        val file=File(context.cacheDir,"ocr-fixtures/controlled-preview.png").apply{parentFile!!.mkdirs()}
        inst.context.assets.open("controlled-shopping.png").use { input -> file.outputStream().use{input.copyTo(it)} }
        val uri=FileProvider.getUriForFile(context,context.packageName+".ocrfixtures",file)
        val monitor=object:Instrumentation.ActivityMonitor(){
            override fun onStartActivity(intent:Intent?):Instrumentation.ActivityResult? {
                val action=intent?.action.orEmpty()
                if(action.endsWith("PICK_IMAGES") || action==Intent.ACTION_OPEN_DOCUMENT || action==Intent.ACTION_GET_CONTENT)
                    return Instrumentation.ActivityResult(Activity.RESULT_OK,Intent().setDataAndType(uri,"image/png")
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
                return null
            }
        }
        inst.addMonitor(monitor)
        try { show("upload_screenshot").performClick() } finally {inst.removeMonitor(monitor)}
        compose.waitUntil(110_000){compose.onAllNodesWithTag("screenshot_preview").fetchSemanticsNodes().isNotEmpty()}
        var task:JsonObject?=null;var newAssets=emptySet<String>()
        compose.waitUntil(90_000){
            task=runCatching{get("/tasks/$tid")}.getOrNull()
            newAssets=task?.let{assets(it)-oldAssets}?:emptySet()
            newAssets.size==1
        }
        val asset=newAssets.single()
        val report=get("/assets/$asset/ocr?task_id=$tid")
        assertTrue(report.getAsJsonArray("lines").size()>0)
        val preview=compose.onNodeWithTag("screenshot_preview")
        preview.performScrollTo().assertIsDisplayed()
        val bitmap=inst.uiAutomation.takeScreenshot() ?: error("no emulator image")
        val directory=File(context.cacheDir,"qa025-screenshot").apply{mkdirs()}
        File(directory,"screenshot-preview.png").outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG,100,it) }
        File(directory,"receipt.json").writeText(JsonObject().apply{
            addProperty("asset_id",asset);addProperty("task_id",tid);addProperty("input","controlled fixture")
            addProperty("preview_displayed",true);addProperty("ocr_lines",report.getAsJsonArray("lines").size())
            addProperty("price_confirmation_sent",false)
        }.toString())
        assertNotEquals("reviewed",report["state"]?.asString)
        // No confirmation: an extracted amount must not automatically become a verified shopping price.
    }
}
