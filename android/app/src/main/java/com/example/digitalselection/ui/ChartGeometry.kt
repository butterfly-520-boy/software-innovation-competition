package com.example.digitalselection.ui

import com.example.digitalselection.model.Series
import java.math.BigDecimal

/** The decoded Double is displayed without an additional rounding operation.
 * This does not recreate decimal digits absent from the current JSON value. */
internal fun sourcePointText(number: Double): String {
    if (!number.isFinite()) return "无来源读数"
    if (number == 0.0) return "0"
    val exact = BigDecimal.valueOf(number).stripTrailingZeros()
    return if (exact.precision() - exact.scale() in -8..15) exact.toPlainString() else exact.toString()
}

internal fun curveReadingText(value: Double?, estimate: Boolean, unit: String): String {
    if (value == null || !value.isFinite()) return "无来源读数"
    return if (estimate) "${axisText(value)} $unit · 曲线估读" else "${sourcePointText(value)} $unit · 来源点"
}

/** Stable ordinal identifies the exact source series, even when several records name one alternative. */
internal fun independentSeries(series: List<Series>, comparable: String): Boolean =
    comparable == "comparable" && series.map { it.alternativeId }.distinct().size == series.size

internal fun curveOrdinalLabel(series: List<Series>, index: Int, title: String): String {
    val id = series[index].alternativeId
    val siblings = series.indices.filter { series[it].alternativeId == id }
    return if (siblings.size == 1) title else "$title · 记录 ${siblings.indexOf(index)+1}"
}

internal data class PlotCoordinate(val x: Float, val y: Float)
internal data class PreparedCurve(val ordinal: Int, val segments: List<List<PlotCoordinate>>, val dotsOnly: Boolean)

/** Static normalized coordinates are prepared once per visible data and scale. */
internal fun prepareCurveGeometry(
    series: List<Series>, ordinals: List<Int>, xScale: PlotScale, yScale: PlotScale, chip: Boolean
): List<PreparedCurve> = ordinals.map { ordinal ->
    val line = series[ordinal]
    val segments = mutableListOf<List<PlotCoordinate>>()
    var run = mutableListOf<PlotCoordinate>()
    fun flush() {
        if (run.isNotEmpty()) {
            segments += run
            run = mutableListOf()
        }
    }
    for (point in line.points) {
        val y = point.y
        if (!point.x.isFinite() || y == null || !y.isFinite()) flush()
        else run += PlotCoordinate(xScale.proportion(point.x), 1f - yScale.proportion(y))
    }
    flush()
    PreparedCurve(ordinal, segments, chip && line.points.size < 4)
}

/** Move across actual source coordinates; an estimate is not a new source point. */
internal fun adjacentCurveX(xs: List<Double>, selected: Double?, forward: Boolean): Double? {
    if (xs.isEmpty()) return null
    if (selected == null || !selected.isFinite()) return if (forward) xs.first() else xs.last()
    val i = xs.binarySearch(selected)
    val next = if (i >= 0) i + (if (forward) 1 else -1)
               else if (forward) -i - 1 else -i - 2
    return xs.getOrNull(next)
}
