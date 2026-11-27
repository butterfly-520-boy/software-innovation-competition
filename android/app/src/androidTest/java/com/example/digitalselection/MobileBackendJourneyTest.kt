package com.example.digitalselection

import android.graphics.Bitmap
import android.view.WindowManager
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.espresso.Espresso.closeSoftKeyboard
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Rule
import org.junit.Test
import org.junit.Before
import org.junit.runner.RunWith
import java.io.File

/** Real phone -> adb reverse -> running FastAPI mock. No injected API/fake responses. */
@RunWith(AndroidJUnit4::class)
class MobileBackendJourneyTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()

    @Before fun keepOwnTestWindowAwake() {
        compose.runOnUiThread { compose.activity.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }
        scrollTo(hasText("模拟演示"))
        compose.onNodeWithText("模拟演示").performClick()
    }

    private fun scrollTo(matcher: SemanticsMatcher) =
        compose.onNodeWithTag("analysis_screen").performScrollToNode(matcher)

    private fun waitResult(version: Int = 1) {
        compose.waitUntil(30_000) {
            compose.onAllNodesWithText("第${version}版", substring = true).fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNodeWithTag("analysis_result").performScrollTo().assertIsDisplayed()
    }

    private fun capture(name: String) {
        val target = if (name == "evidence-detail") compose.onNode(isDialog()) else compose.onRoot()
        val bitmap = target.captureToImage().asAndroidBitmap()
        val file = File(compose.activity.cacheDir, "device-evidence/$name.png")
        file.parentFile?.mkdirs()
        file.outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }

    @Test fun actualTaskBudgetRecalculationAndEvidenceRoundtrip() {
        scrollTo(hasTestTag("start_analysis"))
        compose.onNodeWithTag("start_analysis").performClick()
        waitResult()
        scrollTo(hasTestTag("result_tab_1"))
        compose.onNodeWithTag("result_tab_1").performClick()
        scrollTo(hasTestTag("metric_purchase_cost_alternative_phone_a"))
        capture("same-category-result")

        scrollTo(hasTestTag("analysis_result"))
        compose.onNodeWithText("修改条件").performClick()
        compose.onNodeWithTag("budget_input").assertIsDisplayed()
        compose.onNodeWithTag("budget_input").performTextReplacement("5000")
        closeSoftKeyboard()
        scrollTo(hasTestTag("recalculate_budget"))
        compose.onNodeWithTag("recalculate_budget").performClick()
        waitResult(2)
        scrollTo(hasTestTag("result_tab_1"))
        compose.onNodeWithTag("result_tab_1").performClick()
        scrollTo(hasTestTag("metric_purchase_cost_alternative_phone_a"))
        compose.onNodeWithText("当前已应用预算 5000 CNY", substring = true).assertExists()
        compose.onNodeWithTag("metric_purchase_cost_alternative_phone_a").performClick()
        compose.waitUntil(20_000) { compose.onAllNodesWithText("模拟证据", substring = true).fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithText("证据详情").assertIsDisplayed()
        capture("evidence-detail")
        compose.onNodeWithText("关闭").performClick()

        scrollTo(hasTestTag("curve_plot_block_power"))
        compose.onNodeWithTag("curve_plot_block_power").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("curve_toggle_block_power_alternative_phone_a").assertIsDisplayed().performClick().assertIsNotSelected()
        compose.onNodeWithTag("curve_plot_block_power").performTouchInput { click(Offset(center.x * 4f / 3f, center.y)) }
        compose.onNodeWithText("缺失（120.0 s）", substring = true).performScrollTo().assertIsDisplayed()
        capture("interactive-curve")
    }

    @Test fun confirmationAndSourceFailureAreVisibleAndRecoverable() {
        scrollTo(hasTestTag("query_input"))
        compose.onNodeWithText("信息待确认").performScrollTo().performClick()
        compose.onNodeWithTag("start_analysis").performScrollTo().performClick()
        compose.waitUntil(30_000) { compose.onAllNodesWithText("使用 演示手机A", substring = true).fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithText("使用 演示手机A", substring = true).performClick()
        waitResult(2)
        capture("confirmation-resolved")

        scrollTo(hasTestTag("analysis_result"))
        compose.onNodeWithText("修改条件").performClick()
        scrollTo(hasTestTag("query_input"))
        compose.onNodeWithText("来源缺失").performScrollTo().performClick()
        compose.onNodeWithTag("start_analysis").performScrollTo().performClick()
        waitResult()
        scrollTo(hasTestTag("result_tab_2"))
        compose.onNodeWithTag("result_tab_2").performClick()
        scrollTo(hasText("模拟来源失败"))
        compose.onNodeWithText("保留已有证据", substring = true).assertIsDisplayed()
        capture("partial-source-result")
    }
}
