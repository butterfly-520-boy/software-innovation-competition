package com.example.digitalselection.model

data class AgentModelInfo(val ready:Boolean,val provider:String,val model:String,val location:String)
data class AgentEventView(val sequence:Int,val tool:String,val status:String,val message:String)
data class AgentJob(val id:String,val taskId:String,val state:String,val baseResultId:String,val resultId:String,
    val goal:String,val model:AgentModelInfo,val usage:Map<String,Int>,val limits:Map<String,Int>,
    val events:List<AgentEventView>,val requests:List<String>,val reason:String?,
    val mode:String = "audit", val expectedRevision:Int? = null, val expectedRunId:String? = null,
    val shopping:ShoppingDecision? = null, val updatedAt: String? = null,
    val previousJobId: String? = null, val continuation: ShoppingContinuation? = null) {
    val active:Boolean get()=state in setOf("queued","running")
}

data class ShoppingIntent(val budget: String?, val minStorage: Int?, val minRam: Int?, val maxWeight: Int?,
                          val priorities: List<String>, val excluded: List<String>,
                          val clarifications: List<String>, val interpretation: String)
data class ShoppingFact(val field: String, val display: String, val refs: List<EvidenceRef>)
data class ShoppingRow(val alternativeId: String, val label: String, val state: String,
                       val reasons: List<String>, val facts: List<ShoppingFact>,
                       val jdQuote: AgentQuoteReview? = null)
data class ShoppingGap(val alternativeId: String, val field: String, val action: String, val message: String)
data class ShoppingDecision(val resultId: String, val intent: ShoppingIntent, val status: String,
                            val summary: String, val tradeoff: String, val rows: List<ShoppingRow>,
                            val gaps: List<ShoppingGap>, val followUp: String,
                            val explanationSource: String = "rules", val explanationRefs: List<EvidenceRef> = emptyList())

data class IntentChange(val field: String, val before: String?, val after: String?)
data class ShoppingContinuation(val previousJobId: String, val previousStatus: String, val currentStatus: String,
                                val resultId: String, val changes: List<IntentChange>, val clarificationPending: Boolean)

/** A job may outlive its starting result. Only bind the final decision to the new snapshot. */
internal fun AgentJob.decisionFor(result: AnalysisResult): ShoppingDecision? {
    val report = shopping ?: return null
    if (mode != "purchase" || state !in setOf("completed","needs_input","budget_exhausted") ||
        result.mode != "live" || result.taskId != taskId || result.revision != expectedRevision ||
        result.runId != expectedRunId || result.id != resultId || report.resultId != result.id) return null
    val ids = result.alternatives.map { it.id }.toSet()
    if (report.rows.size != ids.size || report.rows.map { it.alternativeId }.toSet() != ids ||
        report.gaps.any { it.alternativeId !in ids }) return null
    if (report.rows.any { row -> row.jdQuote?.quote?.let { quote ->
            result.alternatives.none { it.id == row.alternativeId && quote.matches(it) }
        } == true }) return null
    val candidateRefs = ids.associateWith { mutableSetOf<EvidenceRef>() }
    fun record(datum: Datum) {
        if (datum.value !is Value.Missing) candidateRefs[datum.alternativeId]?.addAll(datum.basis.refs)
    }
    result.blocks.forEach { block -> when (block) {
        is ResultBlock.Metric -> block.data.forEach(::record)
        is ResultBlock.Matrix -> block.rows.forEach { it.cells.forEach(::record) }
        is ResultBlock.Curve -> block.series.forEach { candidateRefs[it.alternativeId]?.addAll(it.basis.refs) }
        else -> Unit
    } }
    if (report.rows.any { row -> row.label != result.label(row.alternativeId) || row.facts.any { fact ->
            fact.refs.isEmpty() || !result.declaredEvidence.containsAll(fact.refs) ||
                !candidateRefs.getValue(row.alternativeId).containsAll(fact.refs)
        } }) return null
    if (!result.declaredEvidence.containsAll(report.explanationRefs) ||
        !report.rows.flatMap { it.facts }.flatMap { it.refs }.containsAll(report.explanationRefs)) return null
    if (continuation != null && (continuation.previousJobId != previousJobId ||
        continuation.resultId != result.id || continuation.currentStatus != report.status)) return null
    return report
}
