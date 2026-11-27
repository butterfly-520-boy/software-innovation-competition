package com.example.digitalselection

import com.example.digitalselection.ui.JdCatalogRoutes
import com.example.digitalselection.ui.JdCatalogRoutes.Page
import org.junit.Assert.*
import org.junit.Test
import java.net.URI
import java.net.URLDecoder

class JdCatalogRoutesTest {
    @Test fun loginRetainsTheFullPublicCatalogAsTheReturnDestination() {
        val catalog = "https://list.jd.com/list.html?cat=9987&page=2"
        val login = JdCatalogRoutes.loginUrl(catalog)
        assertEquals(Page.Login, JdCatalogRoutes.classify(login))
        assertEquals("passport.jd.com", URI(login).host)
        assertEquals(catalog, URLDecoder.decode(URI(login).rawQuery.removePrefix("ReturnUrl="), "UTF-8"))
    }

    @Test fun productNavigationStaysInAppAndImportsAnUnadornedSku() {
        val mobile = "https://item.m.jd.com/product/100319918295.html?utm_source=catalog"
        assertEquals(Page.Browse, JdCatalogRoutes.classify(mobile))
        assertEquals("https://item.jd.com/100319918295.html", JdCatalogRoutes.productUrl(mobile))
        assertEquals(Page.Browse, JdCatalogRoutes.classify("https://www.jd.com/phb/key_99874aafbe2beeeae786.html"))
        assertEquals(Page.Verify, JdCatalogRoutes.classify("https://cfe.m.jd.com/privatedomain/risk_handler/03101900/"))
        assertNull(JdCatalogRoutes.productUrl("https://list.jd.com/list.html?sku=100319918295"))
    }

    @Test fun externalSchemesAndUntrustedOriginsCannotBecomeCatalogOrLoginPages() {
        for (raw in listOf(
            "openapp.jdmobile://virtual", "intent://jd/#Intent;scheme=openapp.jdmobile;end",
            "https://item.jd.com.example.org/100319918295.html",
            "http://passport.jd.com/new/login.aspx",
            "https://sample@item.jd.com/100319918295.html",
            "https://passport.jd.com:444/new/login.aspx"
        )) {
            assertEquals(Page.Blocked, JdCatalogRoutes.classify(raw))
            assertNull(JdCatalogRoutes.productUrl(raw))
        }
        assertThrows(IllegalArgumentException::class.java) {
            JdCatalogRoutes.loginUrl("https://example.org/")
        }
    }
}
