package com.example.digitalselection

import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test

class HttpShoppingApiTest {
    @Test fun postUsesEnvelopeAndReusesIdempotencyKeyOnRetry() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            server.enqueue(MockResponse().setResponseCode(503).setBody("""{"error":{"code":"TEMPORARY","message":"retry"}}"""))
            server.enqueue(MockResponse().setBody(fixture("same_task")))
            val api = HttpShoppingApi(server.url("/").toString(), "test-session")
            api.create("旅行拍摄", "6000.00", "same_category", "fixed-key")
            val first = server.takeRequest(); val second = server.takeRequest()
            assertEquals("POST", first.method)
            assertEquals("/v1/tasks", first.path)
            assertEquals("fixed-key", first.getHeader("Idempotency-Key"))
            assertEquals(first.getHeader("Idempotency-Key"), second.getHeader("Idempotency-Key"))
            assertEquals("same_category", second.getHeader("X-Mock-Scenario"))
            assertEquals("test-session", second.getHeader("X-Mock-Session"))
            assertEquals(first.body.readUtf8(), second.body.readUtf8())
        }
    }

    @Test fun patchCarriesRevisionAndDoesNotRetryConflict() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            server.enqueue(MockResponse().setResponseCode(412).setBody("""{"error":{"code":"REVISION_CONFLICT","message":"changed"}}"""))
            val api = HttpShoppingApi(server.url("/").toString(), "test-session")
            val task = ContractJson.task(fixture("same_task"))
            try { api.updateBudget(task, "旅行", "5000", "update-key"); fail("Expected version conflict") }
            catch (error: ApiException) { assertEquals(412, error.status); assertEquals("REVISION_CONFLICT", error.code) }
            val request = server.takeRequest()
            assertEquals("PATCH", request.method)
            assertEquals(task.revision.toString(), request.getHeader("If-Task-Revision"))
            assertTrue(request.body.readUtf8().contains("5000"))
            assertEquals(1, server.requestCount)
        }
    }

    @Test fun evidenceRequestKeepsHistoricalVersion() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            server.enqueue(MockResponse().setBody(fixture("evidence")))
            val api = HttpShoppingApi(server.url("/").toString(), "test-session")
            val evidence = ContractJson.evidence(fixture("evidence"))
            api.evidence("task_demo", EvidenceRef(evidence.id, 1))
            assertTrue(server.takeRequest().path.orEmpty().endsWith("?version=1"))
        }
    }

    @Test fun aSecondSharedLinkKeepsTaskRevisionAndShoppingOrigin() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            val original = fixture("same_task")
            val envelope = com.google.gson.JsonParser.parseString(original).asJsonObject
            val task = ContractJson.task(original)
            envelope.add("data", com.google.gson.JsonObject().apply { add("task", envelope.get("data")) })
            server.enqueue(MockResponse().setBody(envelope.toString()))
            val api = HttpShoppingApi(server.url("/").toString(), "test-session", live = true)
            val share = IncomingShare("测试共享商品", "https://item.jd.com/100123456.html")
            val result = api.importShared(task, share, "append-key")
            val request = server.takeRequest()
            assertTrue(request.path.orEmpty().endsWith("/tasks/${task.id}/inputs"))
            assertEquals(task.revision.toString(), request.getHeader("If-Task-Revision"))
            assertEquals(task.id, result.id)
            val input = com.google.gson.JsonParser.parseString(request.body.readUtf8()).asJsonObject
                .getAsJsonArray("inputs").single().asJsonObject
            assertEquals("link", input.get("kind").asString)
            assertEquals("share", input.get("entry").asString)
            assertEquals(share.url, input.getAsJsonObject("payload").get("url").asString)
        }
    }
}
