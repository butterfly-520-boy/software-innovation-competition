package com.example.digitalselection.ui

import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.net.Uri
import android.app.AlertDialog
import androidx.lifecycle.lifecycleScope
import com.example.digitalselection.BuildConfig
import com.example.digitalselection.data.ApiException
import com.example.digitalselection.data.HttpShoppingApi
import com.example.digitalselection.shopping.JD_PACKAGE
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.webkit.CookieManager
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.SystemBarStyle
import androidx.activity.enableEdgeToEdge
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import com.example.digitalselection.MainActivity
import com.example.digitalselection.ui.JdCatalogRoutes.Page
import com.example.digitalselection.ui.theme.WorkspacePalette
import com.example.digitalselection.ui.theme.workspacePalette

private val publicLists = mapOf(
    "phone" to "https://list.jd.com/list.html?cat=9987",
    "computer" to "https://list.jd.com/list.html?cat=670",
    "tablet" to "https://list.jd.com/list.html?cat=670,671,2694",
    "audio" to "https://list.jd.com/list.html?cat=652,828,842",
    "camera" to "https://list.jd.com/list.html?cat=652,654,831"
)

class JdCatalogActivity : ComponentActivity() {
    private lateinit var browser: WebView
    private lateinit var heading: TextView
    private lateinit var notice: TextView
    private lateinit var loading: ProgressBar
    private lateinit var select: Button
    private lateinit var login: Button
    private lateinit var palette: WorkspacePalette
    private lateinit var browseAddress: String
    private lateinit var authorization: SharedPreferences
    private var authBusy = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        authorization = getSharedPreferences(JD_AUTH_PREFS, MODE_PRIVATE)
        val original = intent.getStringExtra("start")
            ?.takeIf { JdCatalogRoutes.classify(it) == Page.Browse }
            ?: publicLists[intent.getStringExtra("category")] ?: publicLists.getValue("phone")
        browseAddress = savedInstanceState?.getString("catalog-address")
            ?.takeIf { JdCatalogRoutes.classify(it) == Page.Browse } ?: original

        val dark = intent.getBooleanExtra("dark", false)
        palette = workspacePalette(dark)
        val bar = if (dark) SystemBarStyle.dark(Color.TRANSPARENT)
            else SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT)
        enableEdgeToEdge(statusBarStyle = bar, navigationBarStyle = bar)

        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(palette.page)
        }
        ViewCompat.setOnApplyWindowInsetsListener(column) { view, insets ->
            val padding = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            view.setPadding(padding.left, padding.top, padding.right, padding.bottom)
            insets
        }
        column.addView(LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(12), dp(6), dp(12), dp(6))
            addView(action("返回货架", "close_jd_directory") { finish() })
            heading = TextView(context).apply {
                text = "京东目录"
                textSize = 19f
                setTextColor(palette.title)
                setTypeface(typeface, Typeface.BOLD)
                gravity = Gravity.CENTER
                maxLines = 1
            }
            addView(heading, LinearLayout.LayoutParams(0, dp(48), 1f))
            login = action("京东 App 授权", "open_jd_login") { authorizeOrCheck() }
            addView(login)
        })
        notice = TextView(this).apply {
            setTextColor(palette.muted)
            textSize = 13f
            setPadding(dp(16), dp(5), dp(16), dp(5))
            visibility = View.GONE
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        column.addView(notice)
        loading = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            isIndeterminate = true
            indeterminateTintList = ColorStateList.valueOf(palette.accent)
            visibility = View.GONE
        }
        column.addView(loading, LinearLayout.LayoutParams(-1, dp(3)))

        browser = WebView(this).apply {
            tag = "jd_in_app_web"
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                allowFileAccess = false
                allowContentAccess = false
                mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                setSupportMultipleWindows(false)
                javaScriptCanOpenWindowsAutomatically = false
                builtInZoomControls = true
                displayZoomControls = false
                useWideViewPort = true
                loadWithOverviewMode = true
            }
            // The first-party session stays inside the WebView cookie store.
            CookieManager.getInstance().setAcceptThirdPartyCookies(this, false)
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                    if (!request.isForMainFrame) return false
                    val raw = request.url.toString()
                    val page = JdCatalogRoutes.classify(raw)
                    if (page == Page.Login) {
                        showNotice("京东目录要求登录，请使用顶部的京东 App 授权入口。")
                        return true
                    }
                    if (page != Page.Blocked) return false
                    if (request.url.scheme == "openapp.jdmobile" || request.url.scheme == "intent") {
                        showNotice("京东目录请求打开客户端。授权请使用顶部入口。")
                    } else if (request.hasGesture()) {
                        showNotice("该链接未在应用内打开。")
                    }
                    return true
                }

                override fun onPageStarted(view: WebView, url: String, favicon: android.graphics.Bitmap?) {
                    val page = JdCatalogRoutes.classify(url)
                    if (page == Page.Login || page == Page.Blocked) {
                        view.stopLoading()
                        loading.visibility = View.GONE
                        showNotice(if (page == Page.Login) "请使用顶部的京东 App 授权入口。" else "未能打开这个京东页面。")
                        return
                    }
                    loading.visibility = View.VISIBLE
                    updateToolbar(page)
                    select.visibility = View.GONE
                }

                override fun onPageFinished(view: WebView, url: String) {
                    if (view.url != url) return
                    val page = JdCatalogRoutes.classify(url)
                    if (page == Page.Browse) browseAddress = url
                    loading.visibility = View.GONE
                    updateToolbar(page)
                    select.visibility = if (JdCatalogRoutes.productUrl(url) != null) View.VISIBLE else View.GONE
                }

                override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                    if (request.isForMainFrame) pageError()
                }

                override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, response: WebResourceResponse) {
                    if (request.isForMainFrame) pageError()
                }
            }
        }
        column.addView(browser, LinearLayout.LayoutParams(-1, 0, 1f))

        select = action("导入当前商品", "import_jd_directory_product") {
            val url = JdCatalogRoutes.productUrl(browser.url) ?: return@action
            startActivity(Intent(this, MainActivity::class.java).apply {
                action = Intent.ACTION_SEND
                type = "text/plain"
                putExtra(Intent.EXTRA_TEXT, url)
                addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            })
            finish()
        }.apply { visibility = View.GONE }
        column.addView(select, LinearLayout.LayoutParams(-1, dp(44)).apply {
            setMargins(dp(14), dp(6), dp(14), dp(8))
        })
        setContentView(column)
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (browser.canGoBack()) browser.goBack()
                else finish()
            }
        })
        load(browseAddress)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        val attempt = intent.getStringExtra(JD_AUTH_FROM_CALLBACK)
        if (attempt != null && attempt == authorization.getString(JD_PENDING_ATTEMPT, null)) {
            checkAuthorization(attempt)
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        outState.putString("catalog-address", browseAddress)
        super.onSaveInstanceState(outState)
    }

    override fun onDestroy() {
        if (::browser.isInitialized) {
            (browser.parent as? LinearLayout)?.removeView(browser)
            browser.stopLoading()
            browser.destroy()
        }
        super.onDestroy()
    }

    private fun load(url: String) {
        notice.visibility = View.GONE
        browser.loadUrl(url)
    }

    private fun updateToolbar(page: Page) {
        heading.text = if (page == Page.Verify) "京东网页验证" else "京东目录"
    }

    override fun onResume() {
        super.onResume()
        if (::authorization.isInitialized) {
            authorization.getString(JD_PENDING_ATTEMPT, null)?.let { pending ->
                checkAuthorization(pending)
            }
        }
    }

    private fun authorizationApi(): HttpShoppingApi {
        val prefs = getSharedPreferences("connection", MODE_PRIVATE)
        val session = prefs.getString("session", null) ?: error("请从数码选购首页进入京东目录。")
        val address = prefs.getString("base_url", BuildConfig.API_BASE_URL).orEmpty()
        return HttpShoppingApi(address, session, live = true)
    }

    private fun authorizeOrCheck() {
        val pending = authorization.getString(JD_PENDING_ATTEMPT, null)
        if (pending == null) {
            startAuthorization()
        } else {
            AlertDialog.Builder(this).setTitle("京东 App 授权")
                .setItems(arrayOf("查看授权结果", "重新发起授权")) { _, index ->
                    if (index == 0) checkAuthorization(pending) else startAuthorization()
                }
                .setNegativeButton("关闭", null).show()
        }
    }

    private fun startAuthorization() {
        if (authBusy) return
        if (packageManager.getLaunchIntentForPackage(JD_PACKAGE) == null) {
            showNotice("请先安装京东 App。")
            return
        }
        authBusy = true
        login.isEnabled = false
        lifecycleScope.launch {
            try {
                val request = authorizationApi().startJdAuthorization()
                if (!JdAuthorizationLinks.isAttempt(request.attempt) ||
                    !JdAuthorizationLinks.isAuthorizePage(request.authorizeUrl)) {
                    showNotice("未取得有效的京东授权入口。")
                    return@launch
                }
                val url = Uri.parse(request.authorizeUrl)
                val destination = Intent(Intent.ACTION_VIEW, url).addCategory(Intent.CATEGORY_BROWSABLE)
                val direct = Intent(destination).setPackage(JD_PACKAGE)
                authorization.edit().putString(JD_PENDING_ATTEMPT, request.attempt)
                    .putString(JD_AUTH_RETURN, browseAddress)
                    .putBoolean(JD_AUTH_DARK, intent.getBooleanExtra("dark", false)).apply()
                try {
                    startActivity(if (direct.resolveActivity(packageManager) != null) direct else destination)
                } catch (error: android.content.ActivityNotFoundException) {
                    authorization.edit().remove(JD_PENDING_ATTEMPT).apply()
                    showNotice("未能交给京东 App 完成授权。")
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: ApiException) {
                showNotice(error.message ?: "京东授权暂时不可用。")
            } catch (_: Exception) {
                showNotice("暂时无法连接授权服务，请重试。")
            } finally {
                authBusy = false
                login.isEnabled = true
            }
        }
    }

    private fun checkAuthorization(attempt: String) {
        if (authBusy || !JdAuthorizationLinks.isAttempt(attempt)) return
        authBusy = true
        lifecycleScope.launch {
            try {
                val outcome = authorizationApi().jdAuthorizationStatus(attempt)
                if (attempt != authorization.getString(JD_PENDING_ATTEMPT, null)) return@launch
                val message = when (outcome) {
                    "authorized" -> "京东授权已确认。"
                    "cancelled" -> "本次京东授权已取消。"
                    "failed" -> "京东未确认本次授权，请重新发起。"
                    else -> "等待京东确认。可以查看结果或重新发起。"
                }
                if (outcome != "pending") authorization.edit().remove(JD_PENDING_ATTEMPT).apply()
                showNotice(message)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: ApiException) {
                if (error.code == "JD_OAUTH_EXPIRED") authorization.edit().remove(JD_PENDING_ATTEMPT).apply()
                showNotice(error.message ?: "暂时无法核对授权状态。")
            } catch (_: Exception) {
                showNotice("暂时无法核对授权状态。")
            } finally {
                authBusy = false
            }
        }
    }

    private fun pageError() {
        loading.visibility = View.GONE
        showNotice("京东页面暂未加载完成，可以返回目录后重试。")
    }

    private fun showNotice(message: String) {
        notice.text = message
        notice.visibility = View.VISIBLE
    }

    private fun action(label: String, key: String, click: () -> Unit) = Button(this).apply {
        text = label
        textSize = 13f
        tag = key
        isAllCaps = false
        setTextColor(palette.accent)
        minWidth = 0
        minHeight = dp(44)
        setPadding(dp(10), 0, dp(10), 0)
        background = RippleDrawable(ColorStateList.valueOf(0x285041b5), GradientDrawable().apply {
            setColor(palette.accentPanel)
            cornerRadius = dp(14).toFloat()
        }, null)
        setOnClickListener { click() }
    }

    private fun dp(value: Int) = (value * resources.displayMetrics.density + .5f).toInt()

    companion object {
        internal fun launch(context: Context, category: String, dark: Boolean) {
            context.startActivity(Intent(context, JdCatalogActivity::class.java)
                .putExtra("category", category).putExtra("dark", dark))
        }

        internal fun open(context: Context, url: String, dark: Boolean): Boolean {
            if (JdCatalogRoutes.classify(url) != Page.Browse) return false
            context.startActivity(Intent(context, JdCatalogActivity::class.java)
                .putExtra("start", url).putExtra("dark", dark))
            return true
        }
    }
}
