package com.example.digitalselection.model

data class AgentPurchaseReason(
    val title: String, val detail: String, val caveat: String, val refs: List<EvidenceRef>, val kind: String
)

data class AgentPurchaseAdvice(val resultId: String, val priority: String, val status: String,
                               val model: String?, val message: String, val reason: AgentPurchaseReason?)
