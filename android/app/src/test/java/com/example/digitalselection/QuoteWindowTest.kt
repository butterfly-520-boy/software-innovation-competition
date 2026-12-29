package com.example.digitalselection

import com.example.digitalselection.model.JdObservedPrice
import com.example.digitalselection.model.freshQuoteAt
import com.example.digitalselection.ui.recent
import com.google.gson.JsonParser
import java.math.BigDecimal
import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Test

class QuoteWindowTest {
    @Test fun quoteAndPhoneReadUseTheSameExactWindow() {
        val resource = requireNotNull(javaClass.getResource("/contracts/quote-window.json"))
        val fixture = JsonParser.parseString(resource.readText()).asJsonObject
        val now = Instant.parse(fixture["now"].asString)
        for (row in fixture["cases"].asJsonArray) {
            val timestamp = row.asJsonArray[0].asString
            val expected = row.asJsonArray[1].asBoolean
            assertEquals(timestamp, expected, freshQuoteAt(timestamp, now))
            assertEquals(timestamp, expected, JdObservedPrice(BigDecimal.ONE, "test", timestamp).recent(now))
        }
    }
}
