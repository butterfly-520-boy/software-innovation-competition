package com.example.digitalselection.ui

import java.net.URI
import java.net.URLEncoder

internal object JdCatalogRoutes {
    enum class Page { Browse, Login, Verify, Blocked }

    private val skuPattern = Regex("^/(?:product/)?([0-9]{6,16})\\.html$")
    private val boardPattern = Regex("^/phb/key_[A-Za-z0-9]{15,40}\\.html$")
    private val shortPattern = Regex("^/[A-Za-z0-9_-]{3,100}/?$")
    private val productHosts = setOf("item.jd.com", "item.m.jd.com")
    private val mobileLogin = setOf("plogin.m.jd.com", "login.m.jd.com")

    private fun uri(raw: String?) = raw?.let { runCatching { URI(it) }.getOrNull() }

    fun owns(raw: String): Boolean {
        val host = uri(raw)?.host?.lowercase()?.trimEnd('.') ?: return false
        return host == "3.cn" || host == "jd.com" || host.endsWith(".jd.com")
    }

    fun classify(raw: String?): Page {
        val url = uri(raw) ?: return Page.Blocked
        if (url.scheme != "https" || url.userInfo != null || url.port !in listOf(-1, 443)) return Page.Blocked
        val path = url.rawPath.orEmpty()
        return when (url.host) {
            "list.jd.com" -> if (path == "/list.html") Page.Browse else Page.Blocked
            "item.jd.com", "item.m.jd.com" -> if (skuPattern.matches(path)) Page.Browse else Page.Blocked
            "www.jd.com" -> if (path == "/" || boardPattern.matches(path)) Page.Browse else Page.Blocked
            "m.jd.com" -> if (path == "/") Page.Browse else Page.Blocked
            "3.cn", "u.jd.com" -> if (shortPattern.matches(path)) Page.Browse else Page.Blocked
            "passport.jd.com" -> if (path == "/new/login.aspx" || path.startsWith("/uc/")) Page.Login else Page.Blocked
            in mobileLogin -> if (path.startsWith("/login/") || path == "/cgi-bin/m/login") Page.Login else Page.Blocked
            "cfe.m.jd.com" -> if (path.startsWith("/privatedomain/risk_handler/")) Page.Verify else Page.Blocked
            "jcap.m.jd.com" -> Page.Verify
            else -> Page.Blocked
        }
    }

    fun productUrl(raw: String?): String? {
        val url = uri(raw) ?: return null
        if (url.host !in productHosts || classify(raw) != Page.Browse) return null
        val sku = skuPattern.matchEntire(url.rawPath)?.groupValues?.get(1) ?: return null
        return "https://item.jd.com/$sku.html"
    }

    fun loginUrl(returnTo: String): String {
        require(classify(returnTo) == Page.Browse)
        return "https://passport.jd.com/new/login.aspx?ReturnUrl=" +
            URLEncoder.encode(returnTo.substringBefore('#'), Charsets.UTF_8.name())
    }
}
