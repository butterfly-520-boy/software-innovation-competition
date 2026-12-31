package com.example.digitalselection.ui

/** A shelf click records only the context in which import was started. Never retain evidence or prices. */
internal data class ShelfImportBaseline(
    val taskId: String?, val resultId: String?, val previousIds: Set<String>,
)

internal enum class ShelfImportOutcome {
    Pending, Error, NeedsConfirmation, ContextChanged, Unverified, Added, Unchanged,
}

internal fun shelfImportOutcome(
    before: ShelfImportBaseline,
    busy: Boolean,
    taskId: String?,
    resultId: String?,
    current: Boolean,
    runState: String?,
    error: String?,
    alternativeIds: Set<String>,
): ShelfImportOutcome {
    if (busy) return ShelfImportOutcome.Pending
    if (error != null) return ShelfImportOutcome.Error
    if (before.taskId != null && taskId != before.taskId) return ShelfImportOutcome.ContextChanged
    if (runState == "needs_confirmation") return ShelfImportOutcome.NeedsConfirmation
    if (taskId == null || resultId == null || !current || runState != "succeeded")
        return ShelfImportOutcome.Unverified
    if (resultId == before.resultId) return ShelfImportOutcome.Unchanged
    return if (alternativeIds.size > before.previousIds.size && alternativeIds.minus(before.previousIds).isNotEmpty())
        ShelfImportOutcome.Added else ShelfImportOutcome.Unchanged
}

internal fun resultTabsFor(live: Boolean): List<Pair<Int,String>> =
    if (live) listOf(0 to "总览",3 to "价格",4 to "测评",1 to "指标",2 to "证据")
    else listOf(0 to "结论",1 to "指标",2 to "证据")

internal fun normalizedResultTab(live: Boolean, requested: Int, hasComparison: Boolean): Int =
    if (hasComparison && resultTabsFor(live).any { it.first == requested }) requested else 0

internal fun useScrollingResultTabs(widthDp: Float, fontScale: Float): Boolean =
    widthDp < 350f || fontScale > 1.25f
