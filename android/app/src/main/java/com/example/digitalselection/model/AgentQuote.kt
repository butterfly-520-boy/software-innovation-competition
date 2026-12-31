package com.example.digitalselection.model

import java.math.BigDecimal
import java.time.OffsetDateTime

/** Only these structured fields may leave the device after an explicit per-request selection. */
data class AgentQuote(
    val alternativeId: String, val productId: String, val variantId: String?,
    val amount: String, val kind: String, val observedAt: String,
    val storageGb: Int, val ramGb: Int?,
) {
    init {
        require(alternativeId.isNotBlank() && productId.isNotBlank() && variantId?.isBlank() != true)
        require(parseBudget(amount) == amount && BigDecimal(amount).signum() > 0)
        require(kind in kinds && storageGb in 64..16384 && (ramGb == null || ramGb in 1..64))
        OffsetDateTime.parse(observedAt)
    }

    fun matches(item: Alternative) =
        alternativeId == item.id && productId == item.productId && variantId == item.variantId

    val configuration: String get() = (ramGb?.let { "${it}GB + " } ?: "") + "${storageGb}GB"

    companion object {
        val kinds = setOf("页面标价", "页面显示价", "补贴后价", "券后价", "会员价", "新人价", "到手价")
    }
}

data class AgentQuoteReview(val quote: AgentQuote, val status: String, val note: String)
