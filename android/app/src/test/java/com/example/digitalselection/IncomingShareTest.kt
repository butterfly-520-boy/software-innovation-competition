package com.example.digitalselection

import com.example.digitalselection.data.*
import com.google.gson.JsonParser
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test

class IncomingShareTest {
    @Test fun shoppingSharePreservesExactLinkAndTitle() {
        val value = IncomingShare.parse("【京东】iPhone 16 Pro Max 256GB https://item.jd.com/123456.html?sku=256。")!!
        assertEquals("https://item.jd.com/123456.html?sku=256", value.url)
        assertTrue(value.title.contains("Pro Max 256GB"))
        assertFalse(value.title.contains("https://"))
    }
    @Test fun textOnlyAndEmptySharesAreHandled() {
        assertNull(IncomingShare.parse("  "))
        assertNull(IncomingShare.parse("Sony WH-1000XM5")!!.url)
        assertTrue(IncomingShare.parse("", "Sony WH-1000XM5")!!.title.contains("Sony"))
    }
    @Test fun credentialsAndNonWebSchemesAreNotLinkInputs() {
        assertNull(IncomingShare.parse("https://user:password@example.com/x")!!.url)
        assertNull(IncomingShare.parse("javascript:alert(1)")!!.url)
    }
    @Test fun linkOnlyNeverUsesExampleProductAsItsQuery() {
        val value = IncomingShare.parse("https://item.jd.com/123456.html")!!
        assertEquals("请识别分享的产品", value.query)
        assertFalse(value.query.contains("iPhone"))
    }
    @Test fun liveCreateUsesSeparateRouteAndSharePayload() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            server.enqueue(MockResponse().setBody(fixture("same_task")))
            val incoming = IncomingShare.parse("iPhone 16 Pro Max https://item.jd.com/123.html")!!
            val api = HttpShoppingApi(server.url("/").toString(), "android_live_session_123456789", live = true, incoming = incoming)
            api.create(incoming.title, null, "same_category", "share-key")
            val request = server.takeRequest()
            assertEquals("/v1/live/tasks", request.path)
            assertEquals("android_live_session_123456789", request.getHeader("X-Client-Session"))
            assertNull(request.getHeader("X-Mock-Scenario"))
            val inputs = JsonParser.parseString(request.body.readUtf8()).asJsonObject.getAsJsonArray("inputs")
            assertEquals("link", inputs[0].asJsonObject.get("kind").asString)
            assertEquals("share", inputs[0].asJsonObject.get("entry").asString)
            assertEquals(incoming.url, inputs[0].asJsonObject.getAsJsonObject("payload").get("url").asString)
        }
    }
}
