package com.example.digitalselection

import com.example.digitalselection.shopping.JdText
import com.example.digitalselection.shopping.extractJdFields
import com.example.digitalselection.shopping.matchesIphonePrice
import org.junit.Assert.*
import org.junit.Test

class JdPriceCaptureTest {
    @Test fun detailWithSplitPriceDigitsUsesTheCombinedSalesLabel() {
        val page = listOf("Apple iPhone 16 Pro 128GB 白色钛金属", "立即购买", "￥", "6", "8", "8", "8",
            "6888元已售500万+,", "已直降411元", "以旧换新，预估仅需¥6003").map { JdText(it) }
        val fields = extractJdFields(page, knownDetail = true)!!
        assertEquals("6888", fields.price)
        assertEquals("页面显示价", fields.priceLabel)
        assertTrue(matchesIphonePrice("iPhone 16 Pro", fields.title.orEmpty()))
        assertNull(extractJdFields(page)?.price)
    }

    @Test fun subsidyPriceIsReadFromDetailInsteadOfTradeInOrUnlabelledAmounts() {
        val fields = extractJdFields(listOf(
            JdText("Apple iPhone 17 Pro 256GB 深蓝色【政府补贴需签收激活】"),
            JdText("¥"), JdText("7498"), JdText("¥8532"),
            JdText("已减¥833.2"), JdText("以旧换新，预估仅需¥7172"), JdText("补贴后¥7498.8"),
        ), knownDetail = true)!!
        assertEquals("7498.8", fields.price)
        assertEquals("补贴后价", fields.priceLabel)
        assertTrue(matchesIphonePrice("iPhone 17 Pro", fields.title.orEmpty()))
    }

    @Test fun differentModelsCapacityAndListingConditionDoNotReplaceTargetPrice() {
        assertTrue(matchesIphonePrice("iPhone 16 Pro · 128GB", "Apple iPhone 16 Pro 128GB 国行"))
        assertFalse(matchesIphonePrice("iPhone 16 Pro", "Apple iPhone 17 Pro 256GB"))
        assertFalse(matchesIphonePrice("iPhone 17 Pro", "Apple iPhone 17 Pro Max 256GB"))
        assertFalse(matchesIphonePrice("iPhone 17 Pro · 512GB", "Apple iPhone 17 Pro 256GB"))
        assertFalse(matchesIphonePrice("iPhone 17 Pro", "Apple iPhone 17 Pro 256GB 仅拆封"))
        assertFalse(matchesIphonePrice("iPhone 17 Pro", "Apple iPhone 17 Pro 256GB 512GB"))
    }
}
