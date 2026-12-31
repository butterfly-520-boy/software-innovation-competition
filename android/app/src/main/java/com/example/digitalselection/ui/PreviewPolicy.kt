package com.example.digitalselection.ui

import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.min

internal const val PreviewMaxInputBytes = 10_485_760
internal const val PreviewMaxSourcePixels = 20_000_000L
internal const val PreviewMaxSourceEdge = 16_384

/** Bound preview memory without changing the original evidence or its normalized coordinates. */
internal fun previewSampleSize(width: Int, height: Int, maxEdge: Int, maxPixels: Long): Int? {
    if (width !in 1..PreviewMaxSourceEdge || height !in 1..PreviewMaxSourceEdge ||
        width.toLong() * height > PreviewMaxSourcePixels || maxEdge < 1 || maxPixels < 1) return null
    var sample = 1
    fun down(size: Int) = (size + sample - 1) / sample
    while (down(width) > maxEdge || down(height) > maxEdge || down(width).toLong() * down(height) > maxPixels) sample *= 2
    return sample
}

internal fun List<Double>.validPreviewBox() =
    size == 4 && all { it.isFinite() && it in 0.0..1.0 } && this[0] < this[2] && this[1] < this[3]

internal data class PreviewCrop(
    val left: Int, val top: Int, val right: Int, val bottom: Int, val sourceWidth: Int, val sourceHeight: Int,
) {
    val width get() = right - left
    val height get() = bottom - top
    val box get() = listOf(left.toDouble()/sourceWidth, top.toDouble()/sourceHeight, right.toDouble()/sourceWidth, bottom.toDouble()/sourceHeight)
}

internal fun previewCrop(width: Int, height: Int, bbox: List<Double>?, crop: Boolean): PreviewCrop {
    require(width > 0 && height > 0)
    if (!crop || bbox?.validPreviewBox() != true) return PreviewCrop(0,0,width,height,width,height)
    val left = floor((bbox[0]-.03).coerceAtLeast(0.0)*width).toInt().coerceIn(0,width-1)
    val top = floor((bbox[1]-.02).coerceAtLeast(0.0)*height).toInt().coerceIn(0,height-1)
    val right = ceil((bbox[2]+.03).coerceAtMost(1.0)*width).toInt().coerceIn(left+1,width)
    val bottom = ceil((bbox[3]+.02).coerceAtMost(1.0)*height).toInt().coerceIn(top+1,height)
    return PreviewCrop(left,top,right,bottom,width,height)
}

internal data class PreviewLayout(val left: Int, val top: Int, val width: Int, val height: Int, val crop: PreviewCrop) {
    fun mapTap(x: Float, y: Float): Pair<Double, Double>? {
        if (!x.isFinite() || !y.isFinite() || x < left || y < top || x > left+width || y > top+height) return null
        val sourceX = (crop.left + (x-left).toDouble()/width*crop.width) / crop.sourceWidth
        val sourceY = (crop.top + (y-top).toDouble()/height*crop.height) / crop.sourceHeight
        return sourceX to sourceY
    }

    /** Viewport of the intersecting evidence rectangle; out-of-crop lines are invisible. */
    fun project(bbox: List<Double>): List<Float>? {
        if (!bbox.validPreviewBox()) return null
        val b = crop.box
        val x0 = maxOf(bbox[0], b[0]); val y0 = maxOf(bbox[1], b[1])
        val x1 = minOf(bbox[2], b[2]); val y1 = minOf(bbox[3], b[3])
        if (x0 >= x1 || y0 >= y1) return null
        val x = left + ((x0-b[0])/(b[2]-b[0])*width).toFloat()
        val y = top + ((y0-b[1])/(b[3]-b[1])*height).toFloat()
        val w = ((x1-x0)/(b[2]-b[0])*width).toFloat()
        val h = ((y1-y0)/(b[3]-b[1])*height).toFloat()
        return listOf(x,y,w,h)
    }
}

internal fun fittedPreview(canvasWidth: Int, canvasHeight: Int, crop: PreviewCrop): PreviewLayout? {
    if (canvasWidth <= 0 || canvasHeight <= 0 || crop.width <= 0 || crop.height <= 0) return null
    val scale = min(canvasWidth.toDouble()/crop.width, canvasHeight.toDouble()/crop.height)
    val width = (crop.width*scale).toInt().coerceIn(1,canvasWidth)
    val height = (crop.height*scale).toInt().coerceIn(1,canvasHeight)
    return PreviewLayout((canvasWidth-width)/2,(canvasHeight-height)/2,width,height,crop)
}

internal fun <T> smallestPreviewHit(items: List<T>, point: Pair<Double,Double>, bbox: (T)->List<Double>): T? =
    items.filter {
        val b=bbox(it)
        b.validPreviewBox() && point.first>=b[0] && point.first<=b[2] && point.second>=b[1] && point.second<=b[3]
    }.minByOrNull { val b=bbox(it); (b[2]-b[0])*(b[3]-b[1]) }
