package com.example.digitalselection

import android.os.Bundle
import android.content.Intent
import android.net.Uri
import androidx.core.content.IntentCompat
import com.example.digitalselection.data.IncomingShare
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.SystemBarStyle
import androidx.compose.foundation.isSystemInDarkTheme
import android.graphics.Color
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.lifecycle.ViewModelProvider
import com.example.digitalselection.model.DemoScenario
import com.example.digitalselection.ui.AnalysisScreen
import com.example.digitalselection.ui.AnalysisViewModel
import com.example.digitalselection.ui.theme.DigitalSelectionTheme
import java.util.UUID

class MainActivity : ComponentActivity() {
    private var shared by mutableStateOf<IncomingShare?>(null)
    private var sharedImage by mutableStateOf<Uri?>(null)

    private fun receive(intent: Intent) {
        if (intent.action != Intent.ACTION_SEND) return
        val type = intent.type.orEmpty()
        if (type.startsWith("text/")) {
            val text = intent.getCharSequenceExtra(Intent.EXTRA_TEXT)
                ?: intent.clipData?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.text
            shared = IncomingShare.parse(text?.toString().orEmpty(), intent.getStringExtra(Intent.EXTRA_SUBJECT))
            sharedImage = null
        } else if (type.startsWith("image/")) {
            val stream = IntentCompat.getParcelableExtra(intent, Intent.EXTRA_STREAM, Uri::class.java)
                ?: intent.clipData?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.uri
            sharedImage = stream?.takeIf { it.scheme == "content" }
            shared = null
        }
    }

    override fun onSaveInstanceState(state: Bundle) {
        state.putString("pending_share_title", shared?.title)
        state.putString("pending_share_url", shared?.url)
        state.putString("pending_share_origin", shared?.origin)
        state.putString("pending_share_image", sharedImage?.toString())
        super.onSaveInstanceState(state)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent); setIntent(intent); receive(intent)
    }
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        if (savedInstanceState == null) receive(intent) else {
            savedInstanceState.getString("pending_share_origin")?.let { origin ->
                shared = IncomingShare(savedInstanceState.getString("pending_share_title").orEmpty(),
                    savedInstanceState.getString("pending_share_url"), origin)
            }
            sharedImage = savedInstanceState.getString("pending_share_image")?.let(Uri::parse)
        }
        val preferences = getSharedPreferences("connection", MODE_PRIVATE)
        val session = preferences.getString("session", null) ?: "android_${UUID.randomUUID()}".also {
            preferences.edit().putString("session", it).apply()
        }
        val model = ViewModelProvider(this)[AnalysisViewModel::class.java]
        // Debug-only entry for repeatable device checks; normal launches do not auto-run.
        val scenario = if (BuildConfig.DEBUG) DemoScenario.entries.firstOrNull { it.wire == intent.getStringExtra("mock_scenario") } ?: DemoScenario.SAME else DemoScenario.SAME
        val autoAnalyze = BuildConfig.DEBUG && intent.getBooleanExtra("auto_analyze", false)
        setContent {
            var live by rememberSaveable { mutableStateOf(!BuildConfig.DEBUG || !intent.hasExtra("mock_scenario")) }
            // Share always opens real mode; scenario extras exist only in debug builds.
            LaunchedEffect(shared, sharedImage) { if (shared != null || sharedImage != null) live = true }
            var address by rememberSaveable { mutableStateOf(preferences.getString("base_url", BuildConfig.API_BASE_URL).orEmpty()) }
            var theme by rememberSaveable { mutableStateOf(preferences.getString("workspace_theme", "system")) }
            val dark = when (theme) { "dark" -> true; "light" -> false; else -> isSystemInDarkTheme() }
            LaunchedEffect(dark) {
                val style = if (dark) SystemBarStyle.dark(Color.TRANSPARENT)
                    else SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT)
                enableEdgeToEdge(statusBarStyle = style, navigationBarStyle = style)
            }
            DigitalSelectionTheme(darkTheme = dark) {
                if (address.isBlank()) Text("此构建尚未配置正式服务地址。")
                else {
                    val effectiveLive = live || shared != null || sharedImage != null
                    val controller = remember(address, effectiveLive) { model.coordinator(address, session, effectiveLive) }
                    AnalysisScreen(controller, address, onAddress = {
                        preferences.edit().putString("base_url", it).apply(); address = it
                    }, darkTheme = dark, onThemeToggle = {
                        theme = if (dark) "light" else "dark"
                        preferences.edit().putString("workspace_theme", theme).apply()
                    }, initialScenario = scenario, autoAnalyze = autoAnalyze && !effectiveLive,
                        offlineScope = address+"|"+session, live = effectiveLive, onMode = { live = it },
                        incoming = shared, incomingImage = sharedImage, onClearShare = { shared = null; sharedImage = null },
                        onImport = { shared = it; live = true })
                }
            }
        }
    }
}
