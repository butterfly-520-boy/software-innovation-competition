package com.example.digitalselection

import android.graphics.Bitmap
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.test.platform.app.InstrumentationRegistry
import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import com.example.digitalselection.ui.*
import org.junit.*
import org.junit.Assert.*
import java.io.File

/** Emulator/component UI replay of real public HTTP captures, not live model inference. */
class AgentChartAdaptiveDeviceTest {
    @get:Rule val compose = createComposeRule()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private fun fixture(name: String) = inst.context.assets.open("$name.json").bufferedReader().use { it.readText() }
    private fun output(name: String) = File(inst.targetContext.cacheDir,"qa025-adaptive/$name").apply { parentFile!!.mkdirs() }
    private fun shot(name: String) {
        output("$name.png").outputStream().use { stream ->
            compose.onRoot().captureToImage().asAndroidBitmap().compress(Bitmap.CompressFormat.PNG,100,stream)
        }
    }
    private fun show(tag: String) = compose.onNodeWithTag(tag).performScrollTo().assertIsDisplayed()

    @Test fun agentFactsAndFullGoalAreAccessibleAtLargeFontAndStaleDecisionIsHidden() {
        val source=ContractJson.result(fixture("actual-professional-agent-result"))
        val saved=AgentJson.job(fixture("actual-professional-agent-job")).copy(goal="再加500元",previousJobId="old_job")
        val shown=mutableStateOf(source)
        var opened=emptyList<EvidenceRef>()
        val api=object:AgentApi {
            override suspend fun agentModel()=saved.model
            override suspend fun agent(taskId:String,jobId:String?)=saved
        }
        compose.setContent {
            val scope=rememberCoroutineScope()
            val controller=remember { AgentCoordinator(api,scope){_,_->} }
            LaunchedEffect(source.taskId) { controller.attach(source.taskId) }
            CompositionLocalProvider(LocalDensity provides Density(LocalDensity.current.density,2f)) {
                MaterialTheme {
                    Column(Modifier.width(300.dp).verticalScroll(rememberScrollState())) {
                        ShoppingAgentCard(shown.value,controller,true,{opened=it},{},{},{},{},emptyMap())
                    }
                }
            }
        }
        compose.waitUntil(10_000){ compose.onAllNodesWithTag("shopping_summary").fetchSemanticsNodes().isNotEmpty() }
        show("shopping_summary").assert(SemanticsMatcher.keyIsDefined(SemanticsProperties.Heading))
        shot("agent-large")
        show("shopping_explanation_evidence").performClick()
        compose.runOnIdle { assertEquals(saved.shopping!!.explanationRefs,opened) }
        val alt=source.alternatives.single().id
        show("shopping_row_$alt").assert(SemanticsMatcher.expectValue(SemanticsProperties.StateDescription,"待核，已收起")).performClick()
        show("shopping_fact_${alt}_0").performClick()
        compose.runOnIdle { assertTrue(opened.isNotEmpty());assertTrue(source.declaredEvidence.containsAll(opened)) }
        shot("agent-fact")
        show("shopping_edit_full_goal").performClick()
        show("shopping_goal").assertTextContains("滚动读出",substring=true)
        assertFalse(show("shopping_goal").fetchSemanticsNode().config.toString().contains("再加500元"))
        compose.runOnIdle { shown.value=source.copy(revision=source.revision+1) }
        compose.onNodeWithTag("shopping_summary").assertDoesNotExist()
        compose.onNodeWithTag("shopping_continue").assertDoesNotExist()
        show("shopping_goal")
        shot("agent-stale")
    }

    @Test fun curveTableDefaultsAtLargeFontAndPagesCiteExactSeriesThenPlotIsReachable() {
        val result=ContractJson.result(fixture("actual-chinese-result"))
        val block=result.blocks.filterIsInstance<ResultBlock.Curve>().first()
        var opened=emptyList<EvidenceRef>()
        compose.setContent {
            CompositionLocalProvider(LocalDensity provides Density(LocalDensity.current.density,2f)) {
                MaterialTheme {
                    Column(Modifier.width(300.dp).verticalScroll(rememberScrollState())) {
                        MeasurementCurve(block,result){opened=it}
                    }
                }
            }
        }
        show("curve_table_note_${block.id}").assertTextContains("不插值",substring=true)
        show("curve_table_evidence_${block.id}_0_0_0").performClick()
        compose.runOnIdle { assertEquals(block.series[0].basis.refs,opened) }
        shot("curve-table-large")
        show("curve_page_next_${block.id}").performClick()
        show("curve_table_evidence_${block.id}_1_0_0").assertIsDisplayed()
        show("curve_view_${block.id}").performClick()
        show("curve_plot_${block.id}").assertIsDisplayed()
        show("curve_axis_x_start_${block.id}").assertIsDisplayed()
        show("curve_axis_x_end_${block.id}").assertIsDisplayed()
        val plot=compose.onNodeWithTag("curve_plot_${block.id}").fetchSemanticsNode().boundsInRoot
        val left=compose.onNodeWithTag("curve_axis_x_start_${block.id}").fetchSemanticsNode().boundsInRoot
        val right=compose.onNodeWithTag("curve_axis_x_end_${block.id}").fetchSemanticsNode().boundsInRoot
        assertTrue("Start label must align to plot origin",kotlin.math.abs(plot.left-left.left)<=2f)
        assertTrue("End label must align to plot end",kotlin.math.abs(plot.right-right.right)<=2f)
        show("curve_point_next_${block.id}").performClick()
        show("curve_point_evidence_${block.id}_0").performClick()
        compose.runOnIdle { assertEquals(block.series[0].basis.refs,opened) }
        shot("curve-plot-large")
    }
}
