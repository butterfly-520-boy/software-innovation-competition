package com.example.digitalselection.ui

import com.example.digitalselection.model.Point
import kotlin.math.abs

/** ContractJson rejects non-increasing X. Never interpolate a missing run or extrapolate. */
internal fun readCurve(points: List<Point>, at: Double, estimateAllowed: Boolean): Pair<Double?, Boolean> {
    if (!at.isFinite()) return null to false
    val pos = points.binarySearchBy(at) { it.x }
    if (pos >= 0) return points[pos].y to false
    val right = -pos - 1
    if (!estimateAllowed || points.size < 4 || right !in 1 until points.size) return null to false
    val l = points[right-1]; val r = points[right]
    val a = l.y ?: return null to false
    val b = r.y ?: return null to false
    return (a + (b-a) * (at-l.x)/(r.x-l.x)) to true
}

internal fun nearestCurveX(xs: List<Double>, x: Double): Double? {
    if (xs.isEmpty() || !x.isFinite()) return null
    val pos=xs.binarySearch(x)
    if (pos >= 0) return xs[pos]
    val right=-pos-1
    if (right==0) return xs.first()
    if (right==xs.size) return xs.last()
    return if (abs(x-xs[right-1]) <= abs(xs[right]-x)) xs[right-1] else xs[right]
}

/** Return a single page; never compose hundreds of cells on an ordinary chart redraw. */
internal fun curvePage(xs: List<Double>, page: Int, size: Int = 6): List<Double> {
    require(size > 0)
    if (xs.isEmpty()) return emptyList()
    val from = page.coerceIn(0,(xs.size-1)/size)*size
    return xs.subList(from,from + minOf(size,xs.size-from))
}
