package com.example.digitalselection.model

data class OcrLine(val id: String,val text: String,val confidence: Double,val bbox: List<Double>)
data class OcrCandidate(val id: String,val lineId: String,val amount: String,val currency: String?,val kind: String,val context: String,val confidence: Double)
data class OcrTarget(val productId: String,val label: String,val match: String)
data class ScreenshotReview(val modelText: String,val amount: String?,val currency: String,val kind: String,val priceLineId: String?,val conditions: String,val targetId: String?)
data class ScreenshotReport(val assetId: String,val revision: Int,val state: String,val width: Int,val height: Int,
    val lines: List<OcrLine>,val candidates: List<OcrCandidate>,val suggestedModel: String,val modelLineId: String?,
    val modelVersion: String,val notices: List<String>,val targets: List<OcrTarget>,val review: ScreenshotReview?)

val screenshotPriceKinds=linkedMapOf("listed" to "标价","coupon" to "券后价","member" to "会员价","installment" to "分期每期","deposit" to "定金","unknown" to "性质未确认")
