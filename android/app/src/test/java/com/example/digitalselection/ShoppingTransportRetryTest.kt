package com.example.digitalselection

import com.example.digitalselection.data.ApiException
import com.example.digitalselection.data.ShoppingTransport
import com.example.digitalselection.data.needsFreshLoopbackRead
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.SocketPolicy
import org.junit.Assert.*
import org.junit.Test
import java.io.IOException
import java.util.concurrent.TimeUnit

class ShoppingTransportRetryTest {
    @Test fun reconnectScopeDoesNotChangeMutationOrExternalOrHttpPolicy() {
        val lost = IOException("test connection interrupted")
        val http = ApiException(503,"TEMPORARY","test HTTP response")
        for (host in listOf("127.0.0.1","localhost","::1")) {
            assertTrue(needsFreshLoopbackRead("GET",host,lost))
            for (method in listOf("POST","PATCH","DELETE","PUT","HEAD")) {
                assertFalse(needsFreshLoopbackRead(method,host,lost))
            }
            assertFalse(needsFreshLoopbackRead("GET",host,http))
        }
        for (host in listOf("10.0.2.2","192.168.1.2","example.com","localhost.example.com","127.1")) {
            assertFalse(needsFreshLoopbackRead("GET",host,lost))
        }
    }

    @Test fun loopbackIoFailureRetriesWithNewConnectionAndSameReadRequest() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            server.enqueue(MockResponse().setBody("warm"))
            server.enqueue(MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AFTER_REQUEST))
            server.enqueue(MockResponse().setBody("current evidence"))
            val transport=ShoppingTransport(server.url("/").toString(),"controlled-test-owner",true)
            val path="/v1/tasks/task_demo/evidence/evidence_demo?version=4"
            assertEquals("warm",transport.request("GET","/v1/health"))
            assertEquals("current evidence",transport.request("GET",path))
            val warm=server.takeRequest(3,TimeUnit.SECONDS)!!
            val failed=server.takeRequest(3,TimeUnit.SECONDS)!!
            val retried=server.takeRequest(3,TimeUnit.SECONDS)!!
            assertEquals(0,warm.sequenceNumber)
            assertEquals(1,failed.sequenceNumber) // same actually warmed socket
            assertEquals(0,retried.sequenceNumber) // independent connection
            assertEquals("/v1/live/tasks/task_demo/evidence/evidence_demo?version=4",failed.path)
            assertEquals(failed.path,retried.path)
            assertEquals("GET",retried.method)
            assertEquals(failed.getHeader("X-Client-Session"),retried.getHeader("X-Client-Session"))
            assertEquals(3,server.requestCount)
        }
    }

    @Test fun twoIoFailuresCannotCreateThirdReadAttempt() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            repeat(2){server.enqueue(MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AFTER_REQUEST))}
            server.enqueue(MockResponse().setBody("should never be consumed"))
            val transport=ShoppingTransport(server.url("/").toString(),"controlled-test-owner",true)
            try {
                transport.request("GET","/v1/storefront?refresh=false&page=2")
                fail("Network error should remain visible")
            } catch (error:IOException) {
                assertFalse(error is ApiException)
            }
            assertEquals(2,server.requestCount)
        }
    }

    @Test fun httpStatusHandlingAndReuseStayUnchanged() = runBlocking {
        MockWebServer().use { server ->
            server.start()
            server.enqueue(MockResponse().setResponseCode(503).setBody("""{"error":{"code":"TEMPORARY","message":"try again"}}"""))
            server.enqueue(MockResponse().setBody("ok"))
            server.enqueue(MockResponse().setResponseCode(404).setBody("""{"error":{"code":"MISSING","message":"not found"}}"""))
            val transport=ShoppingTransport(server.url("/").toString(),"controlled-test-owner",true)
            assertEquals("ok",transport.request("GET","/v1/health"))
            val original=server.takeRequest(3,TimeUnit.SECONDS)!!
            val retried=server.takeRequest(3,TimeUnit.SECONDS)!!
            assertEquals(0,original.sequenceNumber)
            assertEquals(1,retried.sequenceNumber) // existing HTTP 503 policy, no fresh pool
            try {
                transport.request("GET","/v1/tasks/task_missing")
                fail("A 404 must not be retried")
            } catch (error:ApiException) {
                assertEquals(404,error.status)
                assertEquals("MISSING",error.code)
            }
            assertEquals(3,server.requestCount)
        }
    }
}
