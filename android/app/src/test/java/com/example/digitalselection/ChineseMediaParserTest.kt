package com.example.digitalselection

import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import com.google.gson.JsonParser
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test

class ChineseMediaParserTest {
    private fun read(name: String)=javaClass.classLoader!!.getResource("contracts/actual-$name.json")!!.readText()
    @Test fun publicRecordingSourcesKeepAuthorAndMatchedSubjects() {
        val videos=ContractJson.videos(read("chinese-videos"))
        assertEquals(2,videos.videos.size)
        assertTrue(videos.videos.all { it.publisher=="极客湾测试录像" && it.targets.size==1 && it.partCount>0 })
    }
    @Test fun mediastormVideoPreservesProvenanceAndNoTranscriptClaim() {
        val source=ContractJson.videos(read("mediastorm-videos")).videos.single { it.publisher=="影视飓风" }
        assertEquals("影视飓风",source.publisher);assertEquals("946974",source.uploaderId)
        assertEquals("not_exposed_in_public_metadata",source.subtitleStatus)
        assertTrue(localTimestamp(source.publishedAt).startsWith("2024-"))
    }
    @Test fun phoneTestsKeepTheirOwnMetricsAndChargingPrecision() {
        val reviews=ContractJson.reviews(read("chinese-reviews"))
        assertEquals(4,reviews.measurements.size)
        assertEquals(setOf("battery_runtime_socpk_5","charging_duration_full"),reviews.measurements.map { it.evidence.metric }.toSet())
        assertTrue(reviews.measurements.all { it.evidence.conditionValues["anc"]==null })
        assertEquals("1小时51.3分",measuredDuration(Value.Number(111.3,"min")))
    }
    @Test fun chargingCurvesRetainRealPointsAndInputEnergyUnits() {
        val result=ContractJson.result(read("chinese-result"))
        val curves=result.blocks.filterIsInstance<ResultBlock.Curve>()
        assertEquals(2,curves.size)
        assertTrue(curves.all { it.xUnit=="min" && it.yUnit=="Wh" && it.series.size==1 && it.series[0].points.size>2 })
        assertTrue(curves.all { it.conditions.contains("损耗") })
        val durations=ContractJson.reviews(read("chinese-reviews")).measurements.filter { it.evidence.metric=="charging_duration_full" }
        for (curve in curves) {
            val series=curve.series.single();val pid=result.alternatives.single { it.id==series.alternativeId }.productId
            val reported=(durations.single { pid in it.targets }.evidence.value as Value.Number).amount
            assertEquals("Charge time axis must agree with independently reported full duration",reported,series.points.last().x,1.0)
        }
    }
    @Test fun videoEndpointUsesGuestIsolation() = runBlocking {
        MockWebServer().use { server ->
            server.start();server.enqueue(MockResponse().setBody(read("mediastorm-videos")))
            HttpShoppingApi(server.url("/").toString(),"android_test_guest",live=true).videos("task_public")
            val req=server.takeRequest();assertEquals("/v1/live/tasks/task_public/videos",req.path)
            assertEquals("android_test_guest",req.getHeader("X-Client-Session"))
        }
    }
    @Test fun unsupportedMeasurementClaimIsRejected() {
        val obj=JsonParser.parseString(read("mediastorm-videos")).asJsonObject
        obj.getAsJsonObject("data").getAsJsonArray("videos")[0].asJsonObject.getAsJsonObject("video").addProperty("measurement_extracted",true)
        try { ContractJson.videos(obj.toString());fail("Must not treat new video claims as supported analysis") }
        catch (e: ContractException) { assertTrue(e.message.orEmpty().contains("视频分析")) }
    }
}
