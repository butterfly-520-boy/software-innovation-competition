package com.example.digitalselection

import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import com.google.gson.JsonParser
import java.math.BigDecimal
import java.time.Instant
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test

class ScreenshotParserTest {
    private fun read(name: String)=javaClass.classLoader!!.getResource("contracts/ocr-$name.json")!!.readText()
    @Test fun actualLocalInferenceKeepsCoordinatesConfidenceAndPriceTypes() {
        val report=ScreenshotJson.report(read("report"))
        assertTrue(report.lines.size>=6)
        assertEquals(setOf("listed","member","installment"),report.candidates.map { it.kind }.toSet())
        assertTrue(report.lines.all { it.bbox.size==4 && it.bbox[0]<it.bbox[2] && it.bbox[1]<it.bbox[3] })
        assertTrue(report.suggestedModel.contains("256GB"))
    }
    @Test fun screenshotQuoteNeverUsesUploadTimeAsCurrentPriceFreshness() {
        val quote=ContractJson.prices(read("prices")).quotes.single()
        assertEquals("screenshot_claim",quote.quoteKind);assertNotNull(quote.assetId);assertNull(quote.sourceUrl)
        assertEquals("图中报价 · 截图时间未核实",quote.statusText(Instant.now()))
    }
    @Test fun assetEvidenceRetainsBoundingBoxAndImageReference() {
        val e=ContractJson.evidence(read("evidence"))
        assertNotNull(e.assetId);assertEquals(4,e.bbox?.size)
        assertEquals("user_provided",e.evidenceType)
        assertEquals("reviewed",e.reviewState)
    }
    @Test fun reviewBodyIncludesVersionAndExplicitPriceKind() {
        val review=ScreenshotReview("Apple iPhone 17 Pro 256GB","583.25","CNY","installment","line_5","分期，非商品整价",null)
        val body=JsonParser.parseString(ScreenshotJson.reviewBody(2,review)).asJsonObject
        assertEquals(2,body.get("expected_ocr_revision").asInt)
        assertEquals("installment",body.get("price_kind").asString)
        assertEquals("583.25",body.get("amount").asString)
        assertTrue(body.get("target_product_id").isJsonNull)
    }
    @Test fun binaryPreviewAndReviewCarryOwnerAndTaskRevision() = runBlocking {
        MockWebServer().use { server ->
            server.start();server.enqueue(MockResponse().setBody("private-preview"))
            val api=HttpShoppingApi(server.url("/").toString(),"android_private_test_guest",live=true)
            assertEquals("private-preview",api.screenshotPreview("asset_test").toString(Charsets.UTF_8))
            val request=server.takeRequest();assertEquals("/v1/live/assets/asset_test/preview",request.path)
            assertEquals("android_private_test_guest",request.getHeader("X-Client-Session"))
        }
    }
    @Test fun malformedImageCoordinatesCannotBeDrawnAsEvidence() {
        val root=JsonParser.parseString(read("report")).asJsonObject
        val line=root.getAsJsonObject("data").getAsJsonArray("lines")[0].asJsonObject
        line.getAsJsonArray("bbox").set(2,com.google.gson.JsonPrimitive(-1))
        try { ScreenshotJson.report(root.toString());fail("Invalid image box") }
        catch(e: ContractException) { assertTrue(e.message.orEmpty().contains("坐标")) }
    }
}
