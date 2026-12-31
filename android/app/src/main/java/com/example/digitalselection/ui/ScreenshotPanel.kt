package com.example.digitalselection.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.*

@Composable
fun ScreenshotPreview(bytes: ByteArray?,bbox: List<Double>?=null,lines: List<OcrLine> = emptyList(),onLine: ((String)->Unit)?=null,crop: Boolean=false) {
    val preview = rememberBoundedPreview(bytes)
    val bitmap = preview.bitmap
    if (bitmap == null) {
        Text(
            when { preview.loading -> "正在生成有界截图预览…"; bytes == null -> "截图预览尚未加载。"
                else -> "无法生成安全预览；已保存的原始资料不受影响。" },
            modifier = Modifier.testTag("screenshot_preview_status"),
            style = MaterialTheme.typography.bodySmall
        )
        return
    }
    val region = remember(bitmap,bbox,crop) { previewCrop(bitmap.width,bitmap.height,bbox,crop) }
    val image = remember(bitmap) { bitmap.asImageBitmap() }
    val accent=MaterialTheme.colorScheme.primary;val outline=MaterialTheme.colorScheme.tertiary
    val onLineTap by rememberUpdatedState(onLine)
    Canvas(Modifier.fillMaxWidth().height(if(crop) 140.dp else 270.dp)
        .clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surfaceContainerLow)
        .testTag("screenshot_preview").pointerInput(lines,region,onLine!=null) {
            if (onLineTap!=null) detectTapGestures { p ->
                val layout=fittedPreview(size.width,size.height,region) ?: return@detectTapGestures
                val point=layout.mapTap(p.x,p.y) ?: return@detectTapGestures
                smallestPreviewHit(lines,point) { it.bbox }?.let { onLineTap?.invoke(it.id) }
            }
        }) {
        val layout=fittedPreview(size.width.toInt(),size.height.toInt(),region) ?: return@Canvas
        // Draw the source subrectangle directly, avoiding a second cropped Bitmap.
        drawImage(image,srcOffset=IntOffset(region.left,region.top),srcSize=IntSize(region.width,region.height),
            dstOffset=IntOffset(layout.left,layout.top),dstSize=IntSize(layout.width,layout.height))
        fun highlight(b: List<Double>,selected: Boolean) {
            val projected=layout.project(b) ?: return
            drawRect(if(selected) accent else outline.copy(alpha=.35f),
                Offset(projected[0],projected[1]),Size(projected[2],projected[3]),
                style=Stroke(if(selected) 3.dp.toPx() else 1.dp.toPx()))
        }
        if (!crop) lines.filter { it.bbox.validPreviewBox() && it.bbox != bbox }.forEach { highlight(it.bbox,false) }
        if (bbox?.validPreviewBox() == true) highlight(bbox,true)
    }
}

@Composable
fun ScreenshotReviewDialog(state: AnalysisState,onClose:()->Unit,onConfirm:(ScreenshotReview)->Unit) {
    val report=state.screenshotReport
    var model by rememberSaveable(report?.assetId,report?.revision) { mutableStateOf(report?.review?.modelText ?: report?.suggestedModel.orEmpty()) }
    val first=report?.candidates?.firstOrNull { it.kind=="listed" } ?: report?.candidates?.firstOrNull()
    var amount by rememberSaveable(report?.assetId,report?.revision) { mutableStateOf(report?.review?.amount ?: first?.amount.orEmpty()) }
    var currency by rememberSaveable(report?.assetId,report?.revision) { mutableStateOf(report?.review?.currency ?: first?.currency ?: "CNY") }
    var kind by rememberSaveable(report?.assetId,report?.revision) { mutableStateOf(report?.review?.kind ?: first?.kind ?: "unknown") }
    var lineId by rememberSaveable(report?.assetId,report?.revision) { mutableStateOf(report?.review?.priceLineId ?: first?.lineId) }
    var target by rememberSaveable(report?.assetId,report?.revision) { mutableStateOf(report?.review?.targetId ?: report?.targets?.singleOrNull { it.match in listOf("exact_variant","model_reference") }?.productId) }
    var conditions by rememberSaveable(report?.assetId,report?.revision) { mutableStateOf(report?.review?.conditions.orEmpty()) }
    var inspection by rememberSaveable(report?.assetId,report?.revision) { mutableStateOf("all") }
    var focusedLine by rememberSaveable(report?.assetId,report?.revision) { mutableStateOf<String?>(null) }
    var formError by remember(report?.revision) { mutableStateOf<String?>(null) }
    AlertDialog(onDismissRequest=onClose,title={ Text("核对截图资料") },
        text={ Column(Modifier.verticalScroll(rememberScrollState()).testTag("screenshot_review_scroll"),verticalArrangement=Arrangement.spacedBy(10.dp)) {
            if(state.screenshotBusy) { LinearProgressIndicator(Modifier.fillMaxWidth());Text("资料服务正在识别截图…") }
            state.screenshotError?.let { Text(it,color=MaterialTheme.colorScheme.error) }
            if(report!=null) {
                Text("请核对型号、金额和价格类型。上传时间不代表截图时间。",style=MaterialTheme.typography.bodySmall)
                if(report.lines.isEmpty()) Text("未识别到可用文字，可以手工核对，或换一张清晰截图。",style=MaterialTheme.typography.bodySmall)
                val inspectedId = when (inspection) {
                    "model" -> report.modelLineId
                    "price" -> lineId
                    else -> focusedLine ?: lineId
                }
                val selected = report.lines.firstOrNull { it.id == inspectedId }
                Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("all" to "全图", "model" to "型号区域", "price" to "价格区域").forEach { (id, label) ->
                        val enabled = when (id) { "model" -> report.modelLineId != null; "price" -> lineId != null; else -> true }
                        FilterChip(selected = inspection == id, enabled = enabled, onClick = { inspection = id },
                            label = { Text(label) }, modifier = Modifier.testTag("ocr_inspect_$id"))
                    }
                }
                ScreenshotPreview(state.screenshotImage, selected?.bbox, report.lines, onLine = { id ->
                    focusedLine = id
                    report.candidates.firstOrNull { it.lineId == id }?.let { candidate ->
                        lineId = candidate.lineId
                        amount = candidate.amount
                        currency = candidate.currency ?: currency
                        kind = candidate.kind
                    }
                }, crop = inspection != "all" && selected != null)
                selected?.let {
                    val score = (it.confidence * 100).toInt()
                    Text("框选原文：${it.text} · OCR $score%",
                        style = MaterialTheme.typography.bodySmall, modifier = Modifier.testTag("selected_ocr_text"),
                        color = if (score < 85) MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.onSurface)
                }
                Text("图中金额候选",fontWeight=FontWeight.SemiBold)
                report.candidates.forEach { c -> TextButton(onClick={lineId=c.lineId;focusedLine=c.lineId;inspection="price";amount=c.amount;currency=c.currency ?: currency;kind=c.kind},modifier=Modifier.testTag("ocr_candidate_${c.id}")) { Text("${c.currency ?: "币种待核对"} ${c.amount} · ${screenshotPriceKinds[c.kind]}") } }
                OutlinedTextField(model,{model=it.take(300)},label={Text("商品品牌、型号与配置")},modifier=Modifier.fillMaxWidth().testTag("ocr_model_input"))
                OutlinedTextField(amount,{amount=it.take(16)},label={Text("图中金额（可留空）")},modifier=Modifier.fillMaxWidth().testTag("ocr_amount_input"),singleLine=true)
                OutlinedTextField(currency,{currency=it.uppercase().take(3)},label={Text("币种，请核对，如CNY / USD")},modifier=Modifier.fillMaxWidth().testTag("ocr_currency_input"),singleLine=true)
                Row(Modifier.horizontalScroll(rememberScrollState()),horizontalArrangement=Arrangement.spacedBy(6.dp)) {
                    screenshotPriceKinds.forEach { (id,label) -> FilterChip(selected=kind==id,onClick={kind=id},label={Text(label)},modifier=Modifier.testTag("ocr_kind_$id")) }
                }
                if(kind in listOf("installment","deposit","unknown")) Text("当前金额不会作为商品整价参与比较。",style=MaterialTheme.typography.bodySmall,color=MaterialTheme.colorScheme.tertiary)
                if(report.candidates.any { it.lineId==lineId && it.kind in listOf("installment","deposit") } && kind in listOf("listed","coupon","member"))
                    Text("原候选被识别为分期或定金，请对照原图确认是否选错金额。",style=MaterialTheme.typography.bodySmall,color=MaterialTheme.colorScheme.error)
                Text("关联商品",fontWeight=FontWeight.SemiBold)
                TextButton(onClick={target=null},modifier=Modifier.testTag("ocr_target_new")) { Text(if(target==null) "● 作为独立截图商品" else "作为独立截图商品") }
                report.targets.forEach { option -> TextButton(onClick={target=option.productId},modifier=Modifier.testTag("ocr_target_${option.productId}")) { Text((if(target==option.productId) "● " else "")+option.label+if(option.match=="rejected") "（型号/配置待修正）" else "") } }
                OutlinedTextField(conditions,{conditions=it.take(2000)},label={Text("优惠、会员、地区等条件（可补充）")},modifier=Modifier.fillMaxWidth().testTag("ocr_conditions_input"))
                report.notices.forEach { Text(it,style=MaterialTheme.typography.bodySmall) }
                formError?.let { Text(it,color=MaterialTheme.colorScheme.error) }
            }
        } },confirmButton={ TextButton(onClick={
            val parsed=runCatching { parseBudget(amount) }.getOrElse { formError=it.message;return@TextButton }
            if(model.trim().length<2 || !Regex("[A-Z]{3}").matches(currency)){formError="请填写商品型号，并核对三位币种代码。";return@TextButton}
            onConfirm(ScreenshotReview(model.trim(),parsed,currency,kind,lineId,conditions.trim(),target))
        },enabled=report!=null && !state.screenshotBusy && !state.busy && state.task!=null,modifier=Modifier.testTag("confirm_screenshot")) { Text("确认并重新分析") } },
        dismissButton={ TextButton(onClick=onClose) { Text(if(state.screenshotBusy) "停止等待" else "稍后核对") } })
}
