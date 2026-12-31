package com.example.digitalselection

import android.graphics.Bitmap
import android.view.accessibility.AccessibilityNodeInfo
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.google.gson.JsonArray
import com.google.gson.JsonObject
import org.junit.*
import org.junit.Assert.*
import java.io.File

/** Intended for an isolated emulator whose system font scale/display width were explicitly set. */
class WorkspaceSystemScaleDeviceTest {
    @get:Rule val compose=createAndroidComposeRule<MainActivity>()
    private val inst get()=InstrumentationRegistry.getInstrumentation()
    private fun output(name:String)=File(inst.targetContext.cacheDir,"qa025-system-scale/$name").apply{parentFile!!.mkdirs()}
    private fun select(tag:String){
        val node=compose.onNodeWithTag(tag)
        if(!node.isDisplayed())node.performScrollTo()
        node.assertIsDisplayed().performClick()
        compose.onNodeWithTag(tag).assertIsSelected()
    }
    private fun snapshot(name:String){
        val bitmap=inst.uiAutomation.takeScreenshot() ?: error("Cannot capture isolated emulator")
        output("$name.png").outputStream().use{bitmap.compress(Bitmap.CompressFormat.PNG,100,it)}
    }
    private fun tree():JsonArray {
        val out=JsonArray()
        fun visit(node:AccessibilityNodeInfo){
            if(node.isVisibleToUser) {
                val text=node.text?.toString().orEmpty()
                val desc=node.contentDescription?.toString().orEmpty()
                if (text.isNotBlank() || desc.isNotBlank()) out.add(JsonObject().apply {
                    addProperty("text",text);addProperty("description",desc);addProperty("clickable",node.isClickable)
                    addProperty("selected",node.isSelected);addProperty("heading",node.isHeading)
                })
            }
            for(i in 0 until node.childCount)node.getChild(i)?.let(::visit)
        }
        inst.uiAutomation.rootInActiveWindow?.let(::visit)
        return out
    }
    @Test fun realSystemLargeFontAndNarrowWorkspaceExposeSelectableNavigation() {
        val cfg=compose.activity.resources.configuration
        assertTrue("System font scale must be >=1.8, not a simulated assertion",cfg.fontScale>=1.8f)
        assertTrue("System viewport must be narrow",cfg.screenWidthDp<=340)
        val tags=listOf("workspace_shop","workspace_picks","workspace_compare","workspace_reviews","workspace_tools")
        val all=JsonObject().apply{addProperty("fontScale",cfg.fontScale);addProperty("screenWidthDp",cfg.screenWidthDp)}
        for (tag in tags){
            select(tag);compose.waitForIdle()
            snapshot(tag)
            val nodes=tree();assertTrue("Android accessibility bridge must expose visible nodes",nodes.size()>0)
            assertTrue(nodes.any { it.asJsonObject["clickable"].asBoolean })
            all.add(tag,nodes)
        }
        output("accessibility-tree.json").writeText(all.toString())
    }
}
