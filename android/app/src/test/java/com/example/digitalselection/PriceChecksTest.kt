package com.example.digitalselection

import com.example.digitalselection.model.*
import com.example.digitalselection.shopping.*
import com.example.digitalselection.ui.*
import java.time.Instant
import org.junit.Assert.*
import org.junit.Test

class PriceChecksTest {
    private val now = Instant.parse("2026-12-10T13:00:00Z")
    private val phone = Alternative("slot", "iPhone 17 Pro", "pid", "variant")
    private val result = AnalysisResult("r", "t", 1, "run", "live", false, listOf(phone), emptyList())
    private val listing = PriceQuote("entry", "6799.90".toBigDecimal(), "CNY", "pid", "doc", "sku", "shop",
        "CN", "InStock", null, "single_offer", now.toString(), "fresh_snapshot", null, emptyList(),
        configuration = "12GB+256GB · 公开标价")
    private val jd = JdObservedPrice("6499.80".toBigDecimal(), "Apple iPhone 17 Pro 256GB国行", now.toString(), "补贴后价")

    private fun state(vararg quotes: PriceQuote, observed: JdObservedPrice? = null) =
        AnalysisState(result = result, resultIsCurrent = true,
            observedJdPrices = observed?.let { mapOf(phone.id to it) }.orEmpty(),
            prices = PriceReport("t","run",1,quotes.toList(), emptyList()))

    @Test fun networkModelSuffixAndGiftDataDoNotSupplyMemory() {
        assertEquals(MemorySpec(null,256), memorySpec("一加 13T 送200GB云空间 5G+256GB"))
        assertEquals(MemorySpec(null,512), memorySpec("Samsung Galaxy S25+ 512GB"))
        assertEquals(MemorySpec(16,512), memorySpec("小米 13T 16+512GB 赠100G流量"))
    }

    @Test fun directPhoneLookupRejectsAccessoriesAndMultipleModels() {
        assertTrue(canCheckJdPhone("红米 K70 12+256GB"))
        assertTrue(canCheckJdPhone("三星 Galaxy S25 Ultra"))
        assertTrue(canCheckJdPhone("iPhone 17 Pro"))
        assertFalse(canCheckJdPhone("红米 K70 / 红米 K80"))
        assertFalse(canCheckJdPhone("红米 K70 保护套"))
        assertFalse(canCheckJdPhone("平板电脑 12+256GB"))
    }

    @Test fun observationArchiveKeepsThePriceSeparateFromServerEvidence() {
        val saved = result.deviceChecks(mapOf(phone.id to jd)).getValue(phone.id)
        assertEquals("256 GB", saved.input.fields["storage"])
        assertEquals("6499.80 元", saved.input.fields["price"])
        assertEquals("补贴后价", saved.input.fields["terms"])
        assertTrue(saved.refs.isEmpty())
        assertFalse(saved.toString().contains(jd.title))
        assertTrue(result.deviceChecks(mapOf(phone.id to jd.copy(title="iPhone 16 Pro 256GB"))).isEmpty())
    }

    @Test fun normalizedTitleRequiresSelectedRamAndStorageAndRejectsShorthandRanges() {
        assertEquals(MemorySpec(12, 1024), memorySpec("小米 15 5G 12ＧＢ＋１ＴＢ黑色"))
        assertEquals(MemorySpec(8, 256), memorySpec("荣耀 8+256GB 扩展内存 8GB"))
        assertEquals(MemorySpec(8, 128), memorySpec("小米11青春版 骁龙780G 8+128GB"))
        assertEquals(MemorySpec(null, 512), memorySpec("5G 手机 512GB国行"))
        assertFalse(matchesIphonePrice("iPhone 17 Pro 12+256GB", "iPhone 17 Pro 8GB+256GB"))
        assertFalse(matchesIphonePrice("iPhone 17 Pro 12+256GB", "iPhone 17 Pro 256GB"))
        assertFalse(matchesIphonePrice("iPhone 17 Pro", "iPhone 17 Pro 256/512GB"))
        assertFalse(matchesIphonePrice("iPhone 17 Pro", "iPhone 17 Pro/Max 512GB"))
        assertTrue(matchesIphonePrice("iPhone 17 Pro 12+256GB", "iPhone 17 Pro 运行内存12GB 256GB深蓝色"))
    }

    @Test fun punctuationDoesNotTurnThousandsOrRangesIntoPartialAmounts() {
        fun detail(vararg fields: String) = extractJdFields(
            (listOf("Apple iPhone 17 Pro 256GB") + fields).map { JdText(it) }, true)!!
        assertEquals("7498.80", detail("补贴后 ¥7,498.80").price)
        assertEquals("会员价", detail("PLUS价 ￥7，498.80").priceLabel)
        for (line in listOf("¥7,49.80", "¥7498起", "京东价￥7498–7999", "预售价 ￥7000", "¥1299/月", "尾款¥6999")) {
            assertNull(line, detail(line).price)
        }
        assertNull(detail("已选：512GB 黑色", "京东价¥7498").price)
    }

    @Test fun priceCannotMoveWithAReusedSlotOrConflictWithIdentityMatrix() {
        assertFalse(phone.sameListing(phone.copy(productId = "another")))
        assertFalse(phone.sameListing(phone.copy(variantId = "new")))
        assertTrue(phone.sameListing(phone.copy(id = "slot-2")))
        val storage = Datum(phone.id, Value.Text("512"), Basis("normalize_product_identity", emptyList()))
        val row = MatrixRow("机身存储", listOf(storage), "storage_gb")
        val actual = result.copy(blocks = listOf(ResultBlock.Matrix("comparison","配置",listOf(row))))
        assertFalse(actual.acceptsObservation(phone, jd.title))
        assertTrue(listing.conflictsWith(actual, phone))
        assertTrue(actual.acceptsObservation(phone, "iPhone 17 Pro 512GB"))
    }

    @Test fun aNewlyAddedProductMustAlsoMatchItsOwnModelAndVariant() {
        val redmi = phone.copy(label = "Redmi K70 · 12GB+256GB")
        assertTrue(result.acceptsObservation(redmi, "红米 K70 12+256GB 黑色"))
        for (title in listOf("红米 K70 Pro 12+256GB", "红米 K70 16+256GB", "红米 K70 256GB",
                "小米 15 12+256GB", "荣耀 Magic7 Pro 12+256GB", "红米 K70 / 红米 K80 12+256GB")) {
            assertFalse(title, result.acceptsObservation(redmi, title))
        }
        assertTrue(matchesJdListing("Galaxy S25 Ultra", "三星 Galaxy S25 Ultra 12+256GB"))
        assertFalse(matchesJdListing("Galaxy S25", "三星 Galaxy S25+ 12+256GB"))
        assertFalse(matchesJdListing("大疆 Osmo Pocket 4", "大疆 Osmo Pocket 4P"))
    }

    @Test fun staleOrFutureDeviceReadCannotDisplaceACurrentWebsitePrice() {
        val realTime = state(listing, observed = jd)
        assertEquals(jd, realTime.priceChoice(phone, now).observed)
        assertNull(realTime.copy(resultIsCurrent = false).priceChoice(phone, now).observed)
        for (seconds in listOf(-301L, 1L)) {
            val old = jd.copy(observedAt = now.plusSeconds(seconds).toString())
            assertEquals(listing, state(listing, observed = old).priceChoice(phone, now).quote)
        }
        assertFalse(jd.copy(observedAt = "bad").recent(now))
    }

    @Test fun mixedConfigurationsRemainInDetailsWithoutAWinningPrice() {
        val small = listing.copy(quoteKind = "official_store")
        val large = small.copy(key = "entry-2", configuration = "512GB · 官网公开整机价", amount = "8299".toBigDecimal())
        assertNull(state(small, large).priceChoice(phone, now).quote)
        assertEquals(large, state(small, large).priceChoice(phone.copy(label = "iPhone 17 Pro 512GB"), now).quote)
        assertNull(state(listing.copy(quoteKind = "screenshot_claim", selection = "screenshot_confirmed")).priceChoice(phone, now).quote)
        val text = priceGuidance(listOf(PriceChoice(observed = jd), PriceChoice(quote = large))).joinToString()
        assertTrue("机身存储不同" in text && "条件不同" in text && "优惠资格" in text)
        val mismatch = priceGuidance(listOf(PriceChoice(quote = listing), PriceChoice(quote = listing.copy(configuration = "8+256GB"))))
        assertTrue(mismatch.any { "运行内存不同" in it })
    }

    @Test fun validityIsCheckedAgainWhenTheScreenStaysOpen() {
        assertNull(listing.copy(validUntil = "2026-12-10").blockReason(now))
        assertEquals("报价已过期", listing.copy(validUntil = "2026-12-10T20:59:59+08:00").blockReason(now))
        assertEquals("报价已过期", listing.copy(validUntil = "2026-12-10T12:59:59").blockReason(now))
        assertNotNull(listing.copy(validUntil = "oops").blockReason(now))
        assertNotNull(listing.copy(availability = "https://schema.org/OutOfStock").blockReason(now))
        assertNotNull(listing.copy(selection = "not_total_price").blockReason(now))
    }
}
