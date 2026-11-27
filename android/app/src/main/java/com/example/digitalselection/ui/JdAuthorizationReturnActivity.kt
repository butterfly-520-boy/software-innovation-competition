package com.example.digitalselection.ui

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import java.net.URI

internal const val JD_AUTH_PREFS = "jd_authorization"
internal const val JD_PENDING_ATTEMPT = "pending"
internal const val JD_AUTH_RETURN = "catalog"
internal const val JD_AUTH_DARK = "dark"
internal const val JD_AUTH_FROM_CALLBACK = "jd-auth-return"

internal object JdAuthorizationLinks {
    private val attemptId = Regex("[0-9a-f]{32}")

    fun isAttempt(value: String?) = value != null && attemptId.matches(value)

    fun isAuthorizePage(raw: String): Boolean {
        val url = runCatching { URI(raw) }.getOrNull() ?: return false
        return url.scheme == "https" && url.host == "open-oauth.jd.com" && url.userInfo == null &&
            url.port in listOf(-1, 443) && url.rawPath == "/oauth2/to_login" &&
            url.rawFragment == null && url.rawQuery?.split('&')?.contains("scope=snsapi_union_login") == true
    }

    fun returnAttempt(raw: String?): String? {
        val url = raw?.let { runCatching { URI(it) }.getOrNull() } ?: return null
        if (url.scheme != "digitalselection-jd" || url.host != "oauth" || url.path != "/return" ||
            url.userInfo != null || url.port != -1 || url.rawFragment != null) return null
        return url.rawQuery?.takeIf { it.startsWith("attempt=") }?.removePrefix("attempt=")?.takeIf(::isAttempt)
    }
}

class JdAuthorizationReturnActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val prefs = getSharedPreferences(JD_AUTH_PREFS, MODE_PRIVATE)
        val attempt = if (intent.action == Intent.ACTION_VIEW) JdAuthorizationLinks.returnAttempt(intent.dataString) else null
        if (attempt != null && attempt == prefs.getString(JD_PENDING_ATTEMPT, null)) {
            startActivity(Intent(this, JdCatalogActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                putExtra("start", prefs.getString(JD_AUTH_RETURN, null))
                putExtra("dark", prefs.getBoolean(JD_AUTH_DARK, false))
                putExtra(JD_AUTH_FROM_CALLBACK, attempt)
            })
        }
        finish()
    }
}
