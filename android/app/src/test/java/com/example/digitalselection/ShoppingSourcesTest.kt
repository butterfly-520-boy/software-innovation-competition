package com.example.digitalselection

import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import com.google.gson.*
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test

class ShoppingSourcesTest {
    @Test fun historyRestoreAndRefreshUseRealTaskEndpoints() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            val taskRoot = JsonParser.parseString(liveTask()).asJsonObject
            val history = taskRoot.deepCopy()
            history.add("data", JsonObject().apply { add("items", JsonArray().apply { add(taskRoot.getAsJsonObject("data")) }) })
            server.enqueue(MockResponse().setBody(history.toString()))
            server.enqueue(MockResponse().setBody("""{"data":{},"meta":{"data_mode":"live"}}"""))
            server.enqueue(MockResponse().setBody(liveTask()))
            val api = HttpShoppingApi(server.url("/").toString(), "android_history_session_123456789", live = true)
            val task = api.latestTask()!!
            assertEquals("/v1/live/tasks?limit=1", server.takeRequest().path)
            assertEquals(task.id, api.refresh(task, "refresh-key").id)
            val post = server.takeRequest()
            assertEquals("/v1/live/tasks/${task.id}/runs", post.path)
            assertEquals(task.revision.toString(), post.getHeader("If-Task-Revision"))
            assertTrue(post.body.readUtf8().contains("refresh"))
            assertEquals("/v1/live/tasks/${task.id}", server.takeRequest().path)
        }
    }
    @Test fun copiedLinkIsExplicitImportAndNeverAnUnrequestedClipboardRead() {
        val incoming = IncomingShare.parse("https://u.jd.com/Example123", origin = "clipboard")!!
        val root = JsonParser.parseString(ContractJson.createBody(incoming.query, null, incoming)).asJsonObject
        assertEquals("upload", root.getAsJsonArray("inputs")[0].asJsonObject.get("entry").asString)
        assertEquals("clipboard", incoming.origin)
    }
    private fun liveTask(): String {
        val root = JsonParser.parseString(fixture("same_task")).asJsonObject
        root.getAsJsonObject("meta").addProperty("data_mode", "live")
        root.getAsJsonObject("data").add("source_documents", JsonParser.parseString("""[
          {"document_id":"document_live", "source_url":"https://item.jd.com/12345678.html", "platform_key":"jd",
           "fetch_status":"metadata_only", "message":"没有取得可靠售价", "external_id":"12345678", "title":"新型号相机", "collected_at":"2026-11-18T00:00:00Z"}
        ]"""))
        return root.toString()
    }
    @Test fun parsesLiveSkuSourceStatusAndTitleWithoutAssumingPrice() {
        val task = ContractJson.task(liveTask())
        assertEquals("live", task.dataMode)
        assertEquals("12345678", task.sources.single().sku)
        assertEquals("metadata_only", task.sources.single().status)
        assertEquals("新型号相机", task.sources.single().title)
    }
    @Test fun liveHealthChecksDatabaseAndAppendPreservesRevision() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            server.enqueue(MockResponse().setBody("""{"data":{"ready":true},"meta":{"data_mode":"live"}}"""))
            val taskRoot = JsonParser.parseString(liveTask()).asJsonObject
            val wrapped = taskRoot.deepCopy()
            wrapped.add("data", JsonObject().apply { add("task", taskRoot.getAsJsonObject("data")); add("added_input_indexes", JsonArray().apply { add(1) }) })
            server.enqueue(MockResponse().setBody(wrapped.toString()))
            val api = HttpShoppingApi(server.url("/").toString(), "android_source_session_123456789", live = true)
            assertEquals("live", api.checkConnection())
            assertEquals("/v1/live/health", server.takeRequest().path)
            val task = ContractJson.task(liveTask())
            val updated = api.append(task, "https://support.apple.com/zh-cn/125090", "supplement-key")
            assertEquals("12345678", updated.sources.single().sku)
            val request = server.takeRequest()
            assertEquals("/v1/live/tasks/${task.id}/inputs", request.path)
            assertEquals(task.revision.toString(), request.getHeader("If-Task-Revision"))
            assertEquals("supplement-key", request.getHeader("Idempotency-Key"))
            assertTrue(request.body.readUtf8().contains("125090"))
        }
    }
}
