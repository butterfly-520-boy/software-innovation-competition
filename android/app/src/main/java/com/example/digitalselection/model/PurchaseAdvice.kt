package com.example.digitalselection.model

data class AgentPurchaseReason(
    val title: String, val detail: String, val caveat: String, val refs: List<EvidenceRef>, val kind: String,
    val metric: String = "", val dimensionId: String? = null, val narrative: String? = null,
)

data class PurchasePoint(
    val alternativeId: String, val label: String, val value: Double, val display: String, val ref: EvidenceRef,
    val context: String? = null,
)

data class PurchaseDimension(
    val id: String, val metric: String, val winnerId: String?, val gap: String, val unit: String,
    val points: List<PurchasePoint>, val largerIsBetter: Boolean, val priority: String,
    val displayMode: String = "verified", val note: String? = null,
)

data class PurchaseCheck(val source: String, val message: String, val refs: List<EvidenceRef>)

data class AgentPurchaseAdvice(
    val resultId: String, val priority: String, val status: String, val model: String?, val message: String,
    val reason: AgentPurchaseReason?, val dimensions: List<PurchaseDimension> = emptyList(),
    val nextCheck: PurchaseCheck? = null, val tradeoff: PurchaseDimension? = null,
    val inspectedDimensionId: String? = null,
)
