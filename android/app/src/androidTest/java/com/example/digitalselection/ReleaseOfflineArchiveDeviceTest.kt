package com.example.digitalselection

import android.graphics.Bitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.google.gson.JsonObject
import okhttp3.OkHttpClient
import okhttp3.Request
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit

/** 39/S07 partial: current public-evidence archive is readable without the test backend.
 * The x86 AOSP is intentionally not a real ARM phone/model. No model output is fabricated.
 */
class ReleaseOfflineArchiveDeviceTest {
    @get:Rule val compose=createAndroidComposeRule<MainActivity>()
    private val inst get()=InstrumentationRegistry.getInstrumentation()
    private fun show(tag:String,container:String):SemanticsNodeInteraction {
        val node=compose.onNodeWithTag(tag)
        if(compose.onAllNodesWithTag(tag).fetchSemanticsNodes().isEmpty())
            compose.onNodeWithTag(container).performScrollToNode(hasTestTag(tag))
        if(!node.isDisplayed())node.performScrollTo()
        return node.assertIsDisplayed()
    }
    private fun file(name:String)=File(inst.targetContext.cacheDir,"qa100-offline/$name").apply{parentFile!!.mkdirs()}
    private fun shot(name:String){
        val bmp=inst.uiAutomation.takeScreenshot() ?: error("No isolated screenshot")
        file("$name.png").outputStream().use{bmp.compress(Bitmap.CompressFormat.PNG,100,it)}
    }

    @Test fun readExactSavedResultWithBackendStoppedAndNoPhoneModelClaim() {
        val args=InstrumentationRegistry.getArguments()
        val expected=args.getString("qaExpectedResult") ?: error("Requires prior same-build real public UI journey")
        val group=args.getString("qaExpectedGroup") ?: error("Requires prior actual audit group")
        val encodedTitle=args.getString("qaExpectedGroupTitleB64") ?: error("Requires title of the prior actual first audit group")
        val groupTitle=String(java.util.Base64.getDecoder().decode(encodedTitle),Charsets.UTF_8)
        val client=OkHttpClient.Builder().callTimeout(3,TimeUnit.SECONDS).build()
        try {
            client.newCall(Request.Builder().url("http://127.0.0.1:8765/v1/live/health").build()).execute().use{
                fail("Backend must really be stopped during offline archive acceptance (HTTP ${it.code})")
            }
        }catch(_:IOException){ /* absence is a required observed condition */ }
        compose.onNodeWithTag("workspace_tools").assertIsDisplayed().performClick()
        show("open_phone_offline","analysis_screen").performScrollTo().performClick()
        compose.waitUntil(20_000){compose.onAllNodesWithTag("offline_screen").fetchSemanticsNodes().isNotEmpty()}
        compose.waitUntil(20_000){
            compose.onAllNodesWithTag("offline_snapshot_$expected").fetchSemanticsNodes().isNotEmpty() ||
                compose.onAllNodesWithText("切换档案",substring=true).fetchSemanticsNodes().isNotEmpty()
        }
        if(compose.onAllNodesWithTag("offline_snapshot_$expected").fetchSemanticsNodes().isEmpty()){
            val selector=compose.onNodeWithText("切换档案",substring=true)
            if(!selector.isDisplayed())selector.performScrollTo()
            selector.performClick()
        }
        show("offline_snapshot_$expected","offline_screen").performScrollTo().performClick()
        shot("S07-partial-saved-exact-result")
        // Confirm native model is not usable on this isolated no-weight x86 build.
        show("run_phone_model","offline_screen").performScrollTo().assertIsNotEnabled()
        shot("S07-partial-no-phone-model")
        // OfflineStore assigns locally bounded ordinal IDs (group_0 etc.), not server IDs.
        // Bind the first persisted group to the real server group via its ordinal and title.
        val groupTag="offline_group_group_0"
        // Lazy list can precompose group_0 outside the viewport. Scroll by its actual stable key.
        compose.onNodeWithTag("offline_screen").performScrollToKey("group_0")
        compose.waitUntil(10_000){compose.onNodeWithTag(groupTag).isDisplayed()}
        compose.onNodeWithTag(groupTag).assertIsDisplayed().assertTextContains(groupTitle,substring=true).performClick()
        compose.onNodeWithTag(groupTag).assertTextContains("收起",substring=true)
        shot("S07-partial-offline-record")
        file("offline-receipt.json").writeText(JsonObject().apply{
            addProperty("result_id",expected);addProperty("server_group_id",group)
            addProperty("local_group_id","group_0");addProperty("group_title",groupTitle)
            addProperty("backend_reachable",false);addProperty("saved_group_read",true)
            addProperty("phone_model_verified_or_executed",false);addProperty("physical_device",false)
        }.toString())
    }
}
