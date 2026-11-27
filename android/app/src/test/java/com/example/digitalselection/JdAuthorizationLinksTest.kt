package com.example.digitalselection

import com.example.digitalselection.ui.JdAuthorizationLinks
import org.junit.Assert.*
import org.junit.Test

class JdAuthorizationLinksTest {
    @Test fun acceptsOnlyTheOfficialNativeAuthorizationEntry() {
        val official = "https://open-oauth.jd.com/oauth2/to_login?app_key=test&scope=snsapi_union_login"
        assertTrue(JdAuthorizationLinks.isAuthorizePage(official))
        assertFalse(JdAuthorizationLinks.isAuthorizePage(official.replace("snsapi_union_login", "snsapi_app_union_login")))
        assertFalse(JdAuthorizationLinks.isAuthorizePage(official.replace("open-oauth.jd.com", "open-oauth.jd.com.example.org")))
        assertFalse(JdAuthorizationLinks.isAuthorizePage(official.replace("https://", "http://")))
    }

    @Test fun returnCarriesOnlyAnAttemptRatherThanAnOAuthCode() {
        val attempt = "0123456789abcdef0123456789abcdef"
        val route = "digitalselection-jd://oauth/return?attempt=$attempt"
        assertEquals(attempt, JdAuthorizationLinks.returnAttempt(route))
        assertNull(JdAuthorizationLinks.returnAttempt("$route&code=forged"))
        assertNull(JdAuthorizationLinks.returnAttempt(route.replace("/return", "/unrelated")))
        assertNull(JdAuthorizationLinks.returnAttempt(route.replace("oauth", "oauth.example.org")))
    }
}
