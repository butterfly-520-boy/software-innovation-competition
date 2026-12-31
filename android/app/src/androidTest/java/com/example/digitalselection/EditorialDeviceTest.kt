package com.example.digitalselection

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Rect
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.view.inspector.WindowInspector
import android.webkit.WebView
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.example.digitalselection.ui.isOfficialPlayerPage
import com.google.gson.JsonParser
import okhttp3.OkHttpClient
import okhttp3.Request
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

@RunWith(AndroidJUnit4::class)
class EditorialDeviceTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()
    private val context get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val client = OkHttpClient()

    private fun get(path: String): com.google.gson.JsonObject {
        val session = context.getSharedPreferences("connection", 0).getString("session", null)!!
        val request = Request.Builder().url("http://127.0.0.1:8765/v1/live$path")
            .header("X-Client-Session", session).build()
        return client.newCall(request).execute().use {
            check(it.isSuccessful) { "HTTP ${it.code} $path" }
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

    private fun launchHome() {
        compose.runOnUiThread { compose.activity.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }
        compose.onNodeWithTag("workspace_shop").performClick()
    }

    private fun file(name: String) = File(context.cacheDir, "editorial-device/$name").apply { parentFile!!.mkdirs() }
    private fun shot(name: String) {
        file(name).outputStream().use {
            val image = if (name == "player.png") InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot()
                else compose.onAllNodes(isRoot()).onLast().captureToImage().asAndroidBitmap()
            checkNotNull(image).compress(Bitmap.CompressFormat.PNG,100,it)
        }
    }

    @Test fun homeUsesVisualFeedAndPersistsTheme() {
        launchHome()
        show("shop_entry")
        val theme = compose.onNodeWithTag("workspace_theme")
        val wasDark = theme.fetchSemanticsNode().config[androidx.compose.ui.semantics.SemanticsProperties.Text].any { it.text == "浅色" }
        if (wasDark) theme.performClick()
        theme.assertTextContains("深色")
        shot("home-light.png")
        theme.performClick()
        theme.assertTextContains("浅色")
        shot("home-dark.png")
        compose.activityRule.scenario.recreate()
        compose.onNodeWithTag("workspace_theme").assertTextContains("浅色")
        show("shop_entry")
        if (!wasDark) compose.onNodeWithTag("workspace_theme").performClick()
    }

    private fun findPlayer(view: View): WebView? {
        if (view is WebView && view.tag == "digitalselection_bilibili_player") return view
        if (view is ViewGroup) {
            for (index in 0 until view.childCount) findPlayer(view.getChildAt(index))?.let { return it }
        }
        return null
    }

    private data class Played(val official: Boolean, val focused: Boolean, val seconds: Double, val paused: Boolean, val ready: Int, val detail: String)
    private data class ScreenSample(val visible: Double,val colors: IntArray)

    private fun visiblePlayerPixels(): ScreenSample? {
        val webBounds = Rect()
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            val web = WindowInspector.getGlobalWindowViews().firstNotNullOfOrNull(::findPlayer)
            val covered=WindowInspector.getGlobalWindowViews().any { it.findViewWithTag<View>("native_player_poster")?.isShown == true }
            if (web != null && web.hasWindowFocus() && !covered) {
                val location = IntArray(2)
                web.getLocationOnScreen(location)
                webBounds.set(location[0], location[1], location[0] + web.width, location[1] + web.height)
                webBounds.inset(web.width / 5, web.height / 5)
            }
        }
        if (webBounds.isEmpty) return null
        val screen = InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot() ?: return null
        try {
            if (!webBounds.intersect(0, 0, screen.width, screen.height)) return null
            val pixels = ArrayList<Int>()
            var light = 0
            for (y in webBounds.top until webBounds.bottom step 12) {
                for (x in webBounds.left until webBounds.right step 12) {
                    val pixel = screen.getPixel(x, y)
                    pixels.add(pixel)
                    if (maxOf(android.graphics.Color.red(pixel),android.graphics.Color.green(pixel),
                            android.graphics.Color.blue(pixel)) >= 38) light++
                }
            }
            return ScreenSample(light.toDouble() / pixels.size.coerceAtLeast(1),pixels.toIntArray())
        } finally {
            screen.recycle()
        }
    }

    private fun playerState(): Played {
        val latch = CountDownLatch(1)
        var answer = "{}"
        var official = false
        var focused = false
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            val web = WindowInspector.getGlobalWindowViews().firstNotNullOfOrNull(::findPlayer)
            if (web == null) latch.countDown()
            else {
                official = web.url?.let(::isOfficialPlayerPage) == true
                focused = web.hasWindowFocus()
                web.evaluateJavascript(
                    "(()=>{const v=document.querySelector('video');const q=v?.getVideoPlaybackQuality?.();const b=v?.getBoundingClientRect();return {time:v?.currentTime??-1,ready:v?.readyState,paused:v?.paused,width:v?.videoWidth,frames:q?q.totalVideoFrames-q.droppedVideoFrames:null,error:v?.error?.code,rect:b?[b.x,b.y,b.width,b.height]:null,viewport:[innerWidth,innerHeight],display:v?getComputedStyle(v).display:null,visibility:v?getComputedStyle(v).visibility:null}})()"
                ) { answer = it; latch.countDown() }
            }
        }
        check(latch.await(3, TimeUnit.SECONDS)) { "WebView measurement timed out" }
        val payload = JsonParser.parseString(answer).takeIf { it.isJsonObject }?.asJsonObject
        return Played(official, focused, payload?.get("time")?.asDouble ?: -1.0,
            payload?.get("paused")?.asBoolean ?: false, payload?.get("ready")?.asInt ?: 0, answer)
    }

    @Test fun officialReviewActuallyAdvancesInApp() {
        launchHome()
        compose.onNodeWithTag("workspace_reviews").performClick()
        show("video_record_BV1U3gb69EvL").performClick()
        var initial = -1.0
        var latest = -1.0
        var detail = "{}"
        var visible = 0.0
        var movement = 0.0
        var previous: ScreenSample? = null
        var previousTime = -1.0
        try {
            var prepared: Played? = null
            compose.waitUntil(30_000) {
                val state = runCatching { playerState() }.getOrNull()
                prepared = state
                if (state != null) detail = """{"focused":${state.focused},"player":${state.detail}}"""
                state?.official == true && state.focused && state.ready >= 2
            }
            compose.waitUntil(35_000) {
                val state = runCatching { playerState() }.getOrNull()
                if (state != null) detail = """{"focused":${state.focused},"player":${state.detail}}"""
                if (state?.official == true && state.seconds >= 0.0) {
                    if (initial < 0) initial = state.seconds
                    latest = state.seconds
                }
                if (state?.focused == true && latest >= 2.0 && latest - initial >= .75 &&
                    latest - previousTime >= .45) {
                    val sample=visiblePlayerPixels()
                    if (sample != null) {
                        visible=sample.visible
                        val older=previous
                        if (older != null && older.colors.size == sample.colors.size) {
                            val changes=sample.colors.indices.count { i ->
                                val a=sample.colors[i]
                                val b=older.colors[i]
                                val red=kotlin.math.abs(android.graphics.Color.red(a)-android.graphics.Color.red(b))
                                val green=kotlin.math.abs(android.graphics.Color.green(a)-android.graphics.Color.green(b))
                                val blue=kotlin.math.abs(android.graphics.Color.blue(a)-android.graphics.Color.blue(b))
                                maxOf(red,green,blue)>22
                            }
                            movement=changes.toDouble()/sample.colors.size.coerceAtLeast(1)
                        }
                        previous=sample
                        previousTime=latest
                    }
                }
                visible >= .12 && movement >= .08
            }
        } catch (failure: Throwable) {
            file("player-diagnostic.json").writeText(detail)
            if (runCatching { playerState().focused }.getOrDefault(false)) runCatching { shot("player.png") }
            throw failure
        }
        shot("player.png")
        file("playback.json").writeText("""{"provider":"bilibili","bvid":"BV1U3gb69EvL","from":$initial,"to":$latest,"visible_pixel_fraction":$visible,"moving_pixel_fraction":$movement,"foreground_package":"${compose.activity.packageName}","observation":$detail}""")
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            val close = WindowInspector.getGlobalWindowViews().firstNotNullOfOrNull {
                it.findViewWithTag<View>("native_close_player")
            }
            checkNotNull(close).performClick()
        }
        compose.waitUntil(5000) {
            var found=false
            InstrumentationRegistry.getInstrumentation().runOnMainSync {
                found=WindowInspector.getGlobalWindowViews().any { findPlayer(it)!=null }
            }
            !found
        }
        compose.onNodeWithTag("workspace_reviews").assertIsSelected()
    }

    private fun copySource(id: String) {
        compose.runOnUiThread {
            val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            clipboard.setPrimaryClip(ClipData.newPlainText("公开规格测试链接", "https://support.apple.com/zh-cn/$id"))
        }
    }

    @Test fun realCurveShowsAxisAndSampleReadout() {
        launchHome()
        val previous = get("/tasks?limit=30").getAsJsonArray("items").map { it.asJsonObject.get("task_id").asString }.toSet()
        copySource("125090")
        show("paste_product_link").performClick(); show("analyze_shared_product").performClick()
        var task: com.google.gson.JsonObject? = null
        compose.waitUntil(85_000) {
            task = get("/tasks?limit=30").getAsJsonArray("items").map { it.asJsonObject }
                .firstOrNull { it.get("task_id").asString !in previous }
            task?.get("result_is_current")?.asBoolean == true
        }
        val current = task!!
        val path = "/tasks/${current.get("task_id").asString}/results/${current.get("latest_result_id").asString}"
        val raw = get(path)
        val curve = raw.getAsJsonArray("blocks").map { it.asJsonObject }.first { it.get("type").asString == "series_chart" }
        compose.waitUntil(25_000) { compose.onAllNodesWithTag("result_tab_1").fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithTag("result_tab_1").performClick()
        val plot = show("curve_plot_${curve.get("block_id").asString}")
        plot.performTouchInput { click(center) }
        compose.onNodeWithText("点击曲线查看采样值").assertDoesNotExist()
        compose.onNodeWithTag("workspace_result_tabs").assertIsDisplayed()
        shot("chart.png")
        val blockId = curve.get("block_id").asString
        show("curve_table_" + blockId).performClick()
        show("curve_table_note_" + blockId).assertIsDisplayed()
        compose.onNodeWithTag("curve_plot_" + blockId).assertDoesNotExist()
        show("curve_view_" + blockId).performClick()
        show("curve_plot_" + blockId).assertIsDisplayed()
        file("chart.json").writeText("""{"result_id":"${current.get("latest_result_id").asString}","tap_readout":true}""")
    }
}
