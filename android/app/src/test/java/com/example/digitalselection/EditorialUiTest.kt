package com.example.digitalselection

import com.example.digitalselection.ui.clipDuration
import com.example.digitalselection.ui.isOfficialPlayerPage
import com.example.digitalselection.ui.playerUrl
import com.example.digitalselection.ui.isOfficialVideoPage
import com.example.digitalselection.ui.looksLikeShortReplacement
import com.example.digitalselection.ui.videoPageUrl
import com.example.digitalselection.ui.plotScale
import com.example.digitalselection.data.ShelfCategory
import com.example.digitalselection.data.ShelfProduct
import com.example.digitalselection.ui.shelfBrandMatrix
import org.junit.Assert.*
import org.junit.Test

class EditorialUiTest {
    @Test fun shelfMatrixPreservesTheProductsBehindEachCount() {
        fun sku(id: String, brand: String?) = ShelfProduct(id, id, "", null, brand)
        val dji = sku("a", "大疆")
        val unknown = sku("b", " ")
        val camera = ShelfCategory("camera", "影像", "", null, listOf(dji, dji, unknown))
        val phone = ShelfCategory("phone", "手机", "", null,
            listOf(sku("c", "Apple"), sku("d", "华为"), sku("e", "小米"), sku("f", "vivo"), sku("g", "Apple")))
        val (columns, rows) = shelfBrandMatrix(listOf(camera, phone))
        assertEquals(6, columns.size)
        assertEquals(listOf("other", "unknown"), columns.takeLast(2).map { it.id })
        assertEquals(listOf(2, 5), rows.map { row -> row.groups.values.sumOf { it.size } })
        assertEquals(listOf(unknown), rows.first().groups["unknown"])
        assertEquals(listOf(dji), rows.first().groups.values.flatten().filter { it.brand == "大疆" })
        assertTrue(rows.last().groups.values.flatten().none { it.sku == "b" })
    }

    @Test fun scalesRetainAllFiniteObservationsAndReadableTicks() {
        val examples = listOf(0.0 to 238.0, 0.0 to 118.63, -1.3 to 3.1, 0.0 to 0.0)
        examples.forEach { (low, high) ->
            val scale = plotScale(low, high)
            assertTrue(scale.start <= low && scale.end >= high)
            assertTrue(scale.ticks.size in 2..9)
            assertTrue(scale.ticks.zipWithNext().all { (a, b) -> a < b })
            assertEquals(0f, scale.proportion(scale.start), 0f)
            assertEquals(1f, scale.proportion(scale.end), 0f)
        }
    }

    @Test fun playerOnlyAcceptsFixedProviderIdAndPartRange() {
        assertEquals("https://player.bilibili.com/player.html?bvid=BV1yXtjeSEDZ&p=1&autoplay=1&danmaku=0&poster=0",
            playerUrl("BV1yXtjeSEDZ", 1))
        assertThrows(IllegalArgumentException::class.java) { playerUrl("BV1yXtjeSEDZ&autoplay=0", 1) }
        assertThrows(IllegalArgumentException::class.java) { playerUrl("BV1yXtjeSEDZ", 0) }
        assertTrue(isOfficialPlayerPage("https://www.bilibili.com/blackboard/webplayer/mbplayer.html?bvid=BV1yXtjeSEDZ"))
        assertFalse(isOfficialPlayerPage("https://www.bilibili.com/video/BV1yXtjeSEDZ"))
        assertFalse(isOfficialPlayerPage("https://player.bilibili.com.example/player.html"))
    }

    @Test fun verifiedPartAndSourcePageAreBoundToTheSelectedReview() {
        val bvid = "BV1yXtjeSEDZ"
        assertEquals("https://player.bilibili.com/player.html?bvid=$bvid&cid=25911951406&autoplay=1&danmaku=0&poster=0",
            playerUrl(bvid, 1, 25911951406L))
        assertTrue(isOfficialVideoPage(videoPageUrl(bvid, 2), bvid, 2))
        assertTrue(isOfficialVideoPage("https://m.bilibili.com/video/$bvid/", bvid, 1))
        assertFalse(isOfficialVideoPage("https://www.bilibili.com/video/$bvid/?p=1&p=2", bvid, 1))
        assertFalse(isOfficialVideoPage("https://www.bilibili.com/video/BV1U3gb69EvL/", bvid, 1))
        assertFalse(isOfficialVideoPage("https://bilibili.com.example/video/$bvid/", bvid, 1))
    }

    @Test fun briefReplyIsComparedWithPartDurationWhenKnown() {
        assertTrue(looksLikeShortReplacement(1472, 16.74))
        assertFalse(looksLikeShortReplacement(16, 16.0))
        assertFalse(looksLikeShortReplacement(600, 600.0))
        assertFalse(looksLikeShortReplacement(600, null))
        assertFalse(looksLikeShortReplacement(0, 16.74))
    }

    @Test fun coverDurationDisplaysDifferentFromDeviceMetric() {
        assertEquals("24:32", clipDuration(1472))
        assertEquals("7:20:31", clipDuration(26431))
    }
}
