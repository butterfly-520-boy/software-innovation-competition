package com.example.digitalselection.ui

import android.content.Context
import com.example.digitalselection.ui.theme.workspacePalette
import android.content.Intent
import android.content.pm.ActivityInfo
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.Typeface
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.net.Uri
import android.os.Bundle
import android.os.SystemClock
import android.util.Log
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.SystemBarStyle
import androidx.activity.enableEdgeToEdge
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.lifecycleScope
import com.google.gson.JsonParser
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.coroutines.resume

/** Keeps video composition in a hardware-accelerated Android window. */
class ReviewPlaybackActivity : ComponentActivity() {
    private lateinit var web: WebView
    private lateinit var playbackWindow: FrameLayout
    private var fullScreenLayer: FrameLayout? = null
    private var fullScreenCallback: WebChromeClient.CustomViewCallback? = null
    private var inlineOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
    private val fullScreenBack = object : OnBackPressedCallback(false) {
        override fun handleOnBackPressed() { closeFullScreen() }
    }
    private lateinit var frame: FrameLayout
    private lateinit var poster: FrameLayout
    private lateinit var message: TextView
    private lateinit var spinner: ProgressBar
    private lateinit var status: TextView
    private lateinit var playButton: Button
    private lateinit var reloadButton: Button
    private lateinit var sourceButton: Button
    private lateinit var metadata: TextView
    private lateinit var externalButton: Button
    private lateinit var alternateButton: Button
    private lateinit var previousButton: Button
    private lateinit var nextButton: Button
    private lateinit var clip: ReviewClip
    private var relatedClips: List<ReviewClip> = emptyList()
    private var darkTheme = false
    private var observer: Job? = null
    private var part = 1
    private var sourceMode = false
    private var alternateMode = false
    private var pageCommitted = false
    private var active = false
    private var pageFailure: String? = null
    private var exposed = false
    private var observedPlayback = false
    private var manuallyRequested = false

    private var surface = 0
    private var titleColor = 0
    private var secondary = 0
    private var accent = 0
    private var accentSurface = 0

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val id = intent.getStringExtra("bvid").orEmpty()
        if (runCatching { playerUrl(id, 1) }.isFailure) {
            finish()
            return
        }
        val cids = intent.getLongArrayExtra("cids") ?: longArrayOf()
        val lengths = intent.getIntArrayExtra("lengths") ?: intArrayOf()
        clip = ReviewClip(
            bvid = id,
            title = intent.getStringExtra("title").orEmpty(),
            creator = intent.getStringExtra("creator").orEmpty(),
            length = intent.getIntExtra("length", 0),
            cover = intent.getStringExtra("cover"),
            parts = intent.getIntExtra("parts", 1).coerceIn(1, 30),
            verifiedLaptopBaseline = intent.getBooleanExtra("laptop-baseline", false),
            publishedAt = intent.getStringExtra("published-at"),
            segments = cids.indices.map { index ->
                PlaybackSegment(index + 1, cids[index].takeIf { it > 0 }, lengths.getOrElse(index) { 0 })
            }
        )
        part = (savedInstanceState?.getInt("part") ?: 1).coerceIn(1, clip.parts)
        sourceMode = savedInstanceState?.getBoolean("sourceMode") == true
        alternateMode = sourceMode && savedInstanceState?.getBoolean("alternateMode") == true && creatorAlternatePage(id) != null
        window.addFlags(WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED or WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        relatedClips = runCatching {
            Gson().fromJson<List<ReviewClip>>(intent.getStringExtra("related"), object : TypeToken<List<ReviewClip>>() {}.type)
        }.getOrNull().orEmpty().filter { candidate -> runCatching { playerUrl(candidate.bvid, 1) }.isSuccess }
            .distinctBy { it.bvid }.take(8)
        val dark = intent.getBooleanExtra("dark", false)
        darkTheme = dark
        val palette = workspacePalette(dark)
        val pageColor = palette.page
        surface = palette.surface
        titleColor = palette.title
        secondary = palette.muted
        accent = palette.accent
        accentSurface = palette.accentPanel
        val bar = if (dark) SystemBarStyle.dark(Color.TRANSPARENT)
            else SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT)
        enableEdgeToEdge(statusBarStyle = bar, navigationBarStyle = bar)

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(pageColor)
        }
        ViewCompat.setOnApplyWindowInsetsListener(root) { view, insets ->
            val safe = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            view.setPadding(safe.left, safe.top, safe.right, safe.bottom)
            insets
        }
        val header = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(14), dp(7), dp(16), dp(8))
            setBackgroundColor(palette.accentPanel)
            addView(action("‹", "native_close_player", "返回") { finish() }, LinearLayout.LayoutParams(dp(48), dp(48)))
            val title = label("测评播放", 20f, titleColor).apply {
                setTypeface(typeface, Typeface.BOLD)
                setPadding(dp(8), 0, 0, 0)
            }
            addView(title, LinearLayout.LayoutParams(0, dp(48), 1f))
        }
        root.addView(header)

        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, 0, 0, dp(16))
        }
        val scroll = ScrollView(this).apply {
            isFillViewport = true
            addView(content)
        }
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))
        frame = FrameLayout(this).apply {
            background = rounded(Color.BLACK, 10)
            clipToOutline = true
        }
        content.addView(frame, LinearLayout.LayoutParams(-1, dp(210)).apply { topMargin = dp(10); leftMargin = dp(16); rightMargin = dp(16) })
        root.addOnLayoutChangeListener { _, left, top, right, bottom, _, _, _, _ ->
            val width = right - left - root.paddingLeft - root.paddingRight
            val height = bottom - top - root.paddingTop - root.paddingBottom
            if (width > 0 && height > 0) resizePlayer(width, height)
        }
        web = createWebView()
        frame.addView(web, FrameLayout.LayoutParams(-1, -1))
        poster = FrameLayout(this).apply {
            tag = "native_player_poster"
            setOnClickListener { requestPlayback() }
            setBackgroundColor(0xff151b2a.toInt())
        }
        val cover = ImageView(this).apply { scaleType = ImageView.ScaleType.CENTER_CROP }
        poster.addView(cover, FrameLayout.LayoutParams(-1, -1))
        poster.addView(View(this).apply { setBackgroundColor(0x650c1120) }, FrameLayout.LayoutParams(-1, -1))
        val overlay = LinearLayout(this).apply {
            gravity = Gravity.CENTER
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(10), dp(16), dp(10))
            background = rounded(0xd0141925.toInt(), 12)
        }
        spinner = ProgressBar(this, null, android.R.attr.progressBarStyleSmall).apply {
            indeterminateTintList = ColorStateList.valueOf(Color.WHITE)
        }
        overlay.addView(spinner, LinearLayout.LayoutParams(dp(20), dp(20)))
        message = label("", 13f, Color.WHITE).apply { gravity = Gravity.CENTER }
        overlay.addView(message, LinearLayout.LayoutParams(-2, dp(32)))
        poster.addView(overlay, FrameLayout.LayoutParams(-2, -2, Gravity.CENTER))
        frame.addView(poster, FrameLayout.LayoutParams(-1, -1))
        lifecycleScope.launch {
            clip.cover?.let { loadCover(it) }?.let(cover::setImageBitmap)
        }
        content.addView(createDetails(), LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10); leftMargin = dp(16); rightMargin = dp(16) })
        val recommendations = relatedClips.filter { it.bvid != clip.bvid }
        if (recommendations.isNotEmpty()) {
            content.addView(relatedVideos(recommendations), LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(17); leftMargin = dp(16); rightMargin = dp(16) })
        }
        playbackWindow = FrameLayout(this).apply {
            setBackgroundColor(Color.BLACK)
            addView(root, FrameLayout.LayoutParams(-1, -1))
        }
        setContentView(playbackWindow)
        onBackPressedDispatcher.addCallback(this, fullScreenBack)
        loadPlayer()
    }

    private fun relatedVideos(items: List<ReviewClip>) = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        tag = "native_related_videos"
        addView(label("继续观看", 19f, titleColor).apply {
            setTypeface(typeface, Typeface.BOLD)
            setPadding(dp(3), 0, 0, dp(8))
        })
        items.forEach { video ->
            val bg = surface
            val item = LinearLayout(context).apply {
                gravity = Gravity.CENTER_VERTICAL
                setPadding(dp(8), dp(8), dp(9), dp(8))
                background = RippleDrawable(ColorStateList.valueOf(0x332d65dd), rounded(bg, 15), null)
                contentDescription = "播放 ${video.title}"
                isFocusable = true
                setOnClickListener {
                    launch(this@ReviewPlaybackActivity, video, darkTheme, (listOf(clip) + relatedClips).distinctBy { it.bvid })
                    finish()
                }
                val thumb = ImageView(context).apply {
                    background = rounded(accentSurface, 9)
                    clipToOutline = true
                    scaleType = ImageView.ScaleType.CENTER_CROP
                }
                addView(thumb, LinearLayout.LayoutParams(dp(112), dp(66)).apply { rightMargin = dp(10) })
                lifecycleScope.launch { video.cover?.let { loadCover(it) }?.let(thumb::setImageBitmap) }
                addView(LinearLayout(context).apply {
                    orientation = LinearLayout.VERTICAL
                    addView(label(video.title, 14f, titleColor).apply {
                        maxLines = 2
                        ellipsize = android.text.TextUtils.TruncateAt.END
                    })
                    addView(label(listOfNotNull(video.creator.takeIf(String::isNotBlank),
                        video.length.takeIf { it > 0 }?.let(::clipDuration)).joinToString(" · "), 12f, secondary).apply {
                        maxLines = 1
                        ellipsize = android.text.TextUtils.TruncateAt.END
                    })
                }, LinearLayout.LayoutParams(0, -2, 1f))
                addView(label("›", 24f, accent), LinearLayout.LayoutParams(dp(20), -2))
            }
            addView(item, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(8) })
        }
    }

    private fun createDetails() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(16), dp(14), dp(16), dp(12))
        background = rounded(surface, 16)
        addView(label(clip.title, 19f, titleColor).apply { setTypeface(typeface, Typeface.BOLD) })
        metadata = label("", 13f, secondary)
        addView(metadata, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(7) })
        status = label("", 13f, secondary).apply { visibility = View.GONE; setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE) }
        addView(status, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
        val actions = LinearLayout(context).apply { gravity = Gravity.CENTER_VERTICAL }
        playButton = action("播放", "native_resume_player") { requestPlayback() }
        reloadButton = action("重试", "native_reload_player") { loadPlayer() }
        sourceButton = action("原页", "native_original_video") {
            sourceMode = !sourceMode
            alternateMode = false
            loadPlayer()
        }
        actions.addView(playButton, LinearLayout.LayoutParams(0, dp(48), 1f).apply { rightMargin = dp(8) })
        actions.addView(reloadButton, LinearLayout.LayoutParams(0, dp(48), 1f).apply { rightMargin = dp(8) })
        actions.addView(sourceButton, LinearLayout.LayoutParams(0, dp(48), 2f))
        addView(actions, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
        externalButton = action("用浏览器或 B 站打开", "native_external_video") {
            val url = if (alternateMode) creatorAlternatePage(clip.bvid) ?: return@action else videoPageUrl(clip.bvid, part)
            val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url))
            runCatching { startActivity(intent) }.onFailure { showStatus("此设备没有可用的打开方式") }
        }
        addView(externalButton, LinearLayout.LayoutParams(-1, dp(48)).apply { topMargin = dp(8) })
        alternateButton = action("打开作者备选源", "native_creator_alternate") {
            sourceMode = true
            alternateMode = !alternateMode
            loadPlayer()
        }
        addView(alternateButton, LinearLayout.LayoutParams(-1, dp(48)).apply { topMargin = dp(8) })
        if (clip.bvid == "BV1U3gb69EvL") {
            val benchmark = action("查看极客湾续航实测数据", "native_battery_dataset") {
                val url = Uri.parse("https://socpk.com/chart/battery-life-5-0")
                runCatching { startActivity(Intent(Intent.ACTION_VIEW, url)) }
                    .onFailure { showStatus("此设备没有可用的打开方式") }
            }
            addView(benchmark, LinearLayout.LayoutParams(-1, dp(48)).apply { topMargin = dp(8) })
        }
        if (clip.parts > 1) {
            previousButton = action("上一段", "native_previous_part") { part--; loadPlayer() }
            nextButton = action("下一段", "native_next_part") { part++; loadPlayer() }
            addView(LinearLayout(context).apply {
                addView(previousButton, LinearLayout.LayoutParams(0, dp(48), 1f).apply { rightMargin = dp(8) })
                addView(nextButton, LinearLayout.LayoutParams(0, dp(48), 1f))
            }, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })
        }
    }

    private fun createWebView() = WebView(this).apply {
        tag = "digitalselection_bilibili_player"
        setBackgroundColor(Color.BLACK)
        settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            setSupportMultipleWindows(false)
            javaScriptCanOpenWindowsAutomatically = false
            mediaPlaybackRequiresUserGesture = false
        }
        webChromeClient = object : WebChromeClient() {
            override fun onShowCustomView(view: View, callback: CustomViewCallback) {
                openFullScreen(view, callback)
            }

            override fun onHideCustomView() = closeFullScreen()
        }
        webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
                request.url.scheme != "https" ||
                    (request.isForMainFrame && !permittedPage(request.url.toString()))

            override fun onPageCommitVisible(view: WebView, url: String) = markCommitted(url)
            override fun onPageFinished(view: WebView, url: String) = markCommitted(url)

            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame && permittedPage(request.url.toString())) {
                    pageFailure = if (alternateMode) "作者备选源连接失败" else "连接 B 站失败，请重试"
                    Log.i(LOG_TAG, "${clip.bvid} page error=${error.errorCode}")
                }
            }

            override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, response: WebResourceResponse) {
                if (request.isForMainFrame && permittedPage(request.url.toString())) {
                    pageFailure = "当前视频页面暂不可用（${response.statusCode}）"
                    Log.i(LOG_TAG, "${clip.bvid} page HTTP=${response.statusCode}")
                }
            }
        }
    }

    private fun openFullScreen(view: View, callback: WebChromeClient.CustomViewCallback) {
        if (!active || fullScreenLayer != null || web.url?.let(::permittedPage) != true || view.parent != null) {
            callback.onCustomViewHidden()
            return
        }
        val layer = FrameLayout(this).apply {
            tag = "native_fullscreen_player"
            setBackgroundColor(Color.BLACK)
            addView(view, FrameLayout.LayoutParams(-1, -1, Gravity.CENTER))
        }
        inlineOrientation = requestedOrientation
        fullScreenLayer = layer
        fullScreenCallback = callback
        playbackWindow.addView(layer, FrameLayout.LayoutParams(-1, -1))
        fullScreenBack.isEnabled = true
        WindowInsetsControllerCompat(window, playbackWindow).apply {
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            hide(WindowInsetsCompat.Type.systemBars())
        }
        if (!isInMultiWindowMode) requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        Log.i(LOG_TAG, "${clip.bvid} full screen opened")
    }

    private fun closeFullScreen(restoreWindow: Boolean = true) {
        val layer = fullScreenLayer ?: return
        val callback = fullScreenCallback
        fullScreenLayer = null
        fullScreenCallback = null
        fullScreenBack.isEnabled = false
        playbackWindow.removeView(layer)
        layer.removeAllViews()
        if (restoreWindow) {
            requestedOrientation = inlineOrientation
            WindowInsetsControllerCompat(window, playbackWindow).show(WindowInsetsCompat.Type.systemBars())
        }
        callback?.onCustomViewHidden()
        Log.i(LOG_TAG, "${clip.bvid} full screen closed")
    }

    private fun markCommitted(url: String) {
        if (permittedPage(url)) pageCommitted = true
    }

    private fun permittedPage(url: String): Boolean = when {
        alternateMode -> isCreatorAlternatePage(url, clip.bvid)
        sourceMode -> isOfficialVideoPage(url, clip.bvid, part)
        else -> isOfficialPlayerPage(url)
    }

    private fun resizePlayer(width: Int, height: Int) {
        val desired = if (sourceMode) height * 7 / 10 else minOf(width * 9 / 16, height * 3 / 5)
        if (desired > 0 && frame.layoutParams.height != desired) {
            frame.layoutParams = LinearLayout.LayoutParams(-1, desired)
        }
    }

    private fun loadPlayer() {
        closeFullScreen()
        observer?.cancel()
        pageCommitted = false
        pageFailure = null
        exposed = false
        manuallyRequested = false
        observedPlayback = false
        metadata.text = listOfNotNull(
            clip.credit().takeIf(String::isNotBlank),
            if (clip.parts > 1) "第 $part / ${clip.parts} 段" else clip.length.takeIf { it > 0 }?.let(::clipDuration),
            when { alternateMode -> "影视飓风 · YouTube"; sourceMode -> "B 站原页"; else -> "哔哩哔哩" }
        ).joinToString("  ·  ")
        if (clip.parts > 1) {
            previousButton.isEnabled = part > 1
            nextButton.isEnabled = part < clip.parts
        }
        sourceButton.text = if (sourceMode) "返回播放器" else "原页"
        externalButton.visibility = if (sourceMode) View.VISIBLE else View.GONE
        externalButton.text = if (alternateMode) "用浏览器或 YouTube 打开" else "用浏览器或 B 站打开"
        alternateButton.visibility = if (creatorAlternatePage(clip.bvid) != null) View.VISIBLE else View.GONE
        alternateButton.text = if (alternateMode) "查看 B 站原页" else "打开作者备选源"
        playButton.visibility = View.GONE
        reloadButton.visibility = View.GONE
        status.visibility = View.GONE
        message.text = if (sourceMode) "正在打开原页" else "正在加载视频"
        spinner.visibility = View.VISIBLE
        poster.visibility = View.VISIBLE
        poster.isClickable = !sourceMode
        val content = frame.parent as View
        resizePlayer(content.width - content.paddingLeft - content.paddingRight, (content.parent as View).height)
        val segment = clip.segments.firstOrNull { it.page == part }
        val expected = segment?.seconds?.takeIf { it > 0 } ?: if (clip.parts == 1) clip.length else 0
        val cid = segment?.cid
        val url = when {
            alternateMode -> creatorAlternatePage(clip.bvid) ?: return
            sourceMode -> videoPageUrl(clip.bvid, part)
            else -> playerUrl(clip.bvid, part, cid)
        }
        web.stopLoading()
        web.setBackgroundColor(if (sourceMode) Color.WHITE else Color.BLACK)
        web.loadUrl(url)
        observer = lifecycleScope.launch { observePlayback(expected) }
    }

    private suspend fun observePlayback(expected: Int) {
        val openedAt = SystemClock.elapsedRealtime()
        var previousPlayAt: Long? = null
        var attempts = 0
        var shortEndAt: Long? = null
        var blockingErrorAt: Long? = null
        var mediaDuration: Double? = null
        var reportedDelay = false
        while (true) {
            val elapsed = SystemClock.elapsedRealtime() - openedAt
            val failure = pageFailure
            if (failure != null) {
                reportIssue(failure)
                return
            }
            if (active && pageCommitted && web.hasWindowFocus() && web.url?.let(::permittedPage) == true) {
                if (sourceMode) {
                    revealPage()
                    reloadButton.visibility = View.VISIBLE
                    return
                }
                val media = readState()
                if (media != null) {
                    mediaDuration = media.duration
                    val shortReply = looksLikeShortReplacement(expected, media.duration)
                    if (media.error != null) {
                        if (blockingErrorAt == null) blockingErrorAt = elapsed
                        if (elapsed - blockingErrorAt >= 8_000 && !observedPlayback) {
                            Log.i(LOG_TAG, "${clip.bvid} video part=$part media error=${media.error}")
                            reportIssue("外链播放出错，可在 App 内打开原页")
                            return
                        }
                    } else {
                        blockingErrorAt = null
                    }
                    if (media.hasFrame && !shortReply && !exposed) revealPage()
                    val shortEnd = media.ended && shortReply
                    if (shortEnd) {
                        if (shortEndAt == null) shortEndAt = elapsed
                        if (elapsed - shortEndAt >= 2_000) {
                            Log.i(LOG_TAG, "${clip.bvid} part=$part short reply duration=${media.duration} expected=$expected")
                            poster.visibility = View.VISIBLE
                            exposed = false
                            reportIssue("B 站外链仅返回提示短片，请查看原页")
                            return
                        }
                    } else {
                        shortEndAt = null
                    }
                    if (!observedPlayback && media.hasFrame && media.time > .15 && !shortReply) {
                        observedPlayback = true
                        status.visibility = View.GONE
                        reloadButton.visibility = View.GONE
                        Log.i(LOG_TAG, "${clip.bvid} part=$part first playback ms=$elapsed duration=${media.duration} width=${media.width}")
                    }
                    val retryDue = previousPlayAt?.let { elapsed - it >= 1_750 } ?: true
                    if (media.paused && !media.ended && media.error == null &&
                        (!observedPlayback) && (attempts < 3 || manuallyRequested) && retryDue) {
                        previousPlayAt = elapsed
                        attempts++
                        manuallyRequested = false
                        web.evaluateJavascript(PLAY_MEDIA, null)
                    }
                }
            }
            if (!observedPlayback && elapsed >= 5_000 && pageCommitted && !exposed) {
                // Let users reach the official controls while the provider is still starting.
                playButton.visibility = View.VISIBLE
                message.text = "缓冲中 · 可手动播放"
            }
            if (!observedPlayback && elapsed >= 12_000) {
                if (!reportedDelay) {
                    reportedDelay = true
                    Log.i(LOG_TAG, "${clip.bvid} part=$part waiting duration=$mediaDuration attempts=$attempts")
                }
                showStatus("视频源正在准备正片，可继续等待或查看原页")
                if (elapsed >= 30_000) reloadButton.visibility = View.VISIBLE
                // Preserve the ongoing request while the provider is selecting or buffering its stream.
            }
            delay(if (observedPlayback) 1_500 else 250)
        }
    }

    private fun revealPage() {
        exposed = true
        poster.visibility = View.GONE
        playButton.visibility = View.GONE
    }

    private fun requestPlayback() {
        if (sourceMode || !pageCommitted) return
        if (web.url?.let(::permittedPage) != true) return
        manuallyRequested = true
        revealPage()
        web.evaluateJavascript(PLAY_MEDIA, null)
    }

    private fun showStatus(text: String) {
        if (status.text != text) status.text = text
        status.visibility = View.VISIBLE
    }

    private fun reportIssue(text: String) {
        showStatus(text)
        if (!exposed) {
            poster.isClickable = false
            message.text = if (sourceMode) "原页暂不可用" else "播放暂不可用"
            spinner.visibility = View.GONE
        }
        playButton.visibility = View.GONE
        reloadButton.visibility = View.VISIBLE
    }

    private suspend fun readState(): MediaState? = withTimeoutOrNull(1_000) {
        suspendCancellableCoroutine { callback ->
            web.evaluateJavascript(VIDEO_STATE) { value ->
                if (!callback.isActive) return@evaluateJavascript
                val media = runCatching {
                    val state = JsonParser.parseString(value).asJsonObject
                    MediaState(
                        state["time"].asDouble, state["width"].asInt, state["ready"].asInt,
                        state["frames"]?.takeUnless { it.isJsonNull }?.asInt,
                        state["error"]?.takeUnless { it.isJsonNull }?.asInt,
                        state["duration"]?.takeUnless { it.isJsonNull }?.asDouble,
                        state["paused"].asBoolean, state["ended"].asBoolean
                    )
                }.getOrNull()
                callback.resume(media)
            }
        }
    }

    private data class MediaState(
        val time: Double, val width: Int, val ready: Int, val frames: Int?, val error: Int?,
        val duration: Double?, val paused: Boolean, val ended: Boolean
    ) {
        val hasFrame: Boolean get() = width > 0 && ready >= 2 && (frames?.let { it > 0 } ?: (time > .15))
    }

    override fun onResume() {
        super.onResume()
        active = true
        if (::web.isInitialized) web.onResume()
    }

    override fun onPause() {
        active = false
        if (::web.isInitialized) {
            if (web.url?.let(::permittedPage) == true) web.evaluateJavascript("document.querySelectorAll('video,audio').forEach(v => v.pause())", null)
            web.onPause()
        }
        super.onPause()
    }

    override fun onSaveInstanceState(output: Bundle) {
        output.putInt("part", part)
        output.putBoolean("sourceMode", sourceMode)
        output.putBoolean("alternateMode", alternateMode)
        super.onSaveInstanceState(output)
    }

    override fun onDestroy() {
        observer?.cancel()
        closeFullScreen(restoreWindow = false)
        if (::web.isInitialized) {
            frame.removeView(web)
            web.stopLoading()
            web.destroy()
        }
        super.onDestroy()
    }

    private fun dp(value: Int) = (value * resources.displayMetrics.density + .5f).toInt()

    private fun rounded(color: Int, radius: Int) = GradientDrawable().apply {
        setColor(color)
        cornerRadius = dp(radius).toFloat()
    }

    private fun label(value: String, size: Float, color: Int) = TextView(this).apply {
        text = value
        textSize = size
        setTextColor(color)
        gravity = Gravity.CENTER_VERTICAL
    }

    private fun action(value: String, key: String, description: String? = null, click: () -> Unit) = Button(this).apply {
        text = value
        textSize = if (description == null) 13f else 25f
        contentDescription = description
        tag = key
        isAllCaps = false
        minWidth = 0
        minHeight = 0
        setPadding(dp(5), 0, dp(5), 0)
        setTextColor(ColorStateList(
            arrayOf(intArrayOf(-android.R.attr.state_enabled), intArrayOf()),
            intArrayOf(secondary, accent)
        ))
        background = RippleDrawable(ColorStateList.valueOf(0x332d65dd), rounded(accentSurface, 12), null)
        setOnClickListener { click() }
    }

    companion object {
        internal fun launch(context: Context, clip: ReviewClip, dark: Boolean, related: List<ReviewClip> = emptyList()) {
            val segments = (1..clip.parts.coerceIn(1, 30)).map { page -> clip.segments.firstOrNull { it.page == page } }
            context.startActivity(Intent(context, ReviewPlaybackActivity::class.java)
                .putExtra("bvid", clip.bvid).putExtra("title", clip.title).putExtra("creator", clip.creator)
                .putExtra("parts", clip.parts).putExtra("length", clip.length)
                .putExtra("cids", segments.map { it?.cid ?: 0L }.toLongArray())
                .putExtra("lengths", segments.map { it?.seconds ?: 0 }.toIntArray())
                .putExtra("cover", clip.cover).putExtra("dark", dark)
                .putExtra("laptop-baseline", clip.verifiedLaptopBaseline).putExtra("published-at", clip.publishedAt)
                .putExtra("related", Gson().toJson(related.take(8))))
        }

        private const val LOG_TAG = "ReviewPlayback"
        private const val PLAY_MEDIA = "document.querySelector('video')?.play().catch(() => {})"
        private const val VIDEO_STATE = """
            (() => {
                const v = document.querySelector('video');
                if (!v) return null;
                const q = v.getVideoPlaybackQuality?.();
                return { time: v.currentTime, width: v.videoWidth, ready: v.readyState,
                  frames: q ? q.totalVideoFrames - q.droppedVideoFrames : null, error: v.error?.code ?? null,
                  duration: Number.isFinite(v.duration) ? v.duration : null, paused: v.paused, ended: v.ended };
            })()
        """
    }
}
