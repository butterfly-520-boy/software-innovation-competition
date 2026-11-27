package com.example.digitalselection

import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import com.example.digitalselection.ui.AnalysisCoordinator
import com.google.gson.JsonParser
import java.io.IOException
import java.time.OffsetDateTime
import kotlinx.coroutines.*
import kotlinx.coroutines.test.*
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test

private fun actual(name: String) = PriceMediaIntegrationTest::class.java.classLoader!!.getResource("contracts/actual-$name.json")!!.readText()

private open class LiveReportsApi : ShoppingApi {
    val savedTask = ContractJson.task(actual("price-media-task"))
    val savedResult = ContractJson.result(actual("price-media-result"))
    val savedPrices = ContractJson.prices(actual("prices"))
    val savedReviews = ContractJson.reviews(actual("reviews"))
    override suspend fun checkConnection() = "live"
    override suspend fun create(query: String, budget: String?, scenario: String, key: String) = savedTask
    override suspend fun updateBudget(task: Task, query: String, budget: String?, key: String) = savedTask
    override suspend fun confirm(task: Task, product: Product, key: String) = savedTask
    override suspend fun task(id: String) = savedTask
    override suspend fun run(id: String) = savedTask.run
    override suspend fun result(taskId: String, resultId: String) = savedResult
    override suspend fun product(id: String) = Product(id,id,null)
    override suspend fun evidence(taskId: String, ref: EvidenceRef) = savedReviews.measurements.first().evidence
    override suspend fun prices(taskId: String) = savedPrices
    override suspend fun reviews(taskId: String) = savedReviews
}

@OptIn(ExperimentalCoroutinesApi::class)
class PriceMediaIntegrationTest {
    @Test fun actualQuotesKeepCurrencySkuAndNoCheckoutClaim() {
        val report = ContractJson.prices(actual("prices"))
        assertEquals(2,report.quotes.size)
        assertTrue(report.quotes.all { it.currency == "USD" && it.market == "US" && it.refs.isNotEmpty() && it.sku != null })
        val invalid = JsonParser.parseString(actual("prices")).asJsonObject
        invalid.getAsJsonObject("data").getAsJsonArray("quotes")[0].asJsonObject.addProperty("checkout_verified",true)
        try { ContractJson.prices(invalid.toString()); fail("Unrecognised checkout claim must not be presented as listing data") }
        catch (e: ContractException) { assertTrue(e.message.orEmpty().contains("报价性质")) }
    }

    @Test fun actualMediaKeepsAncStatesSampleCaveatAndMinutes() {
        val report = ContractJson.reviews(actual("reviews"))
        assertEquals(3,report.measurements.size)
        assertEquals(setOf("on","off"),report.measurements.map { it.evidence.conditionValues["anc"] }.toSet())
        assertTrue(report.measurements.any { it.evidence.conditionValues["sample_status"] == "pre-production sample" })
        assertTrue(report.measurements.all { (it.evidence.value as Value.Number).unit == "min" && it.targets.isNotEmpty() })
        assertEquals("31小时53分",measuredDuration(Value.Number(1913.0,"min")))
    }

    @Test fun openPageBecomesStaleWhenSnapshotAgesWithoutAnotherNetworkRequest() {
        val q = ContractJson.prices(actual("prices")).quotes.first().copy(freshness="fresh_snapshot")
        val observed = OffsetDateTime.parse(q.collectedAt).toInstant()
        assertFalse(q.isStale(observed.plusSeconds(299)))
        assertTrue(q.isStale(observed.plusSeconds(301)))
        assertTrue(q.statusText(observed.plusSeconds(301)).contains("建议刷新"))
        assertEquals("报价已过期",q.copy(selection="expired").statusText(observed))
    }

    @Test fun liveReportsUseGuestHeaderAndSeparateEndpoints() = runBlocking {
        MockWebServer().use { server ->
            server.start();server.enqueue(MockResponse().setBody(actual("prices")));server.enqueue(MockResponse().setBody(actual("reviews")))
            val api = HttpShoppingApi(server.url("/").toString(),"android_test_guest",live=true)
            api.prices("task_test");api.reviews("task_test")
            val price = server.takeRequest();val review = server.takeRequest()
            assertEquals("/v1/live/tasks/task_test/prices",price.path)
            assertEquals("/v1/live/tasks/task_test/reviews",review.path)
            assertEquals("android_test_guest",price.getHeader("X-Client-Session"))
            assertNull(review.getHeader("X-Mock-Session"))
        }
    }

    @Test fun liveResultLoadsBothReportsWithMatchingVersion() = runTest {
        val api = LiveReportsApi();val c = AnalysisCoordinator(api,this)
        c.analyze("public link","",DemoScenario.SINGLE);advanceUntilIdle()
        assertTrue(c.state.value.resultIsCurrent)
        assertEquals(2,c.state.value.prices?.quotes?.size)
        assertEquals(3,c.state.value.reviews?.measurements?.size)
        assertFalse(c.state.value.pricesLoading || c.state.value.reviewsLoading)
    }

    @Test fun staleReportRevisionCannotReplaceCurrentPricesButCoreResultRemains() = runTest {
        val api = object : LiveReportsApi() { override suspend fun prices(taskId: String) = savedPrices.copy(revision=savedTask.revision+1) }
        val c = AnalysisCoordinator(api,this);c.analyze("public link","",DemoScenario.SINGLE);advanceUntilIdle()
        assertTrue(c.state.value.resultIsCurrent)
        assertNull(c.state.value.prices);assertNotNull(c.state.value.pricesError)
        assertNotNull(c.state.value.reviews)
    }

    @Test fun priceNetworkFailureDoesNotHideSuccessfulMediaAndCanBeRetried() = runTest {
        var fail = true
        val api = object : LiveReportsApi() { override suspend fun prices(taskId: String): PriceReport { if (fail) throw IOException("network");return savedPrices } }
        val c = AnalysisCoordinator(api,this);c.analyze("public link","",DemoScenario.SINGLE);advanceUntilIdle()
        assertTrue(c.state.value.resultIsCurrent);assertNotNull(c.state.value.reviews)
        assertNull(c.state.value.prices);assertNotNull(c.state.value.pricesError)
        fail=false;c.reloadReports();advanceUntilIdle()
        assertEquals(2,c.state.value.prices?.quotes?.size);assertNull(c.state.value.pricesError)
    }

    @Test fun mediaForAnUnrelatedProductIsNotDisplayed() = runTest {
        val api = object : LiveReportsApi() { override suspend fun reviews(taskId: String) = savedReviews.copy(measurements=savedReviews.measurements.map { it.copy(targets=listOf("unrelated_product")) }) }
        val c = AnalysisCoordinator(api,this);c.analyze("public link","",DemoScenario.SINGLE);advanceUntilIdle()
        assertNotNull(c.state.value.prices);assertNull(c.state.value.reviews)
        assertNotNull(c.state.value.reviewsError);assertTrue(c.state.value.resultIsCurrent)
    }
}
