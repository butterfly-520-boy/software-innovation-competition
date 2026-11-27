package com.example.digitalselection.ui

import android.graphics.Bitmap
import android.graphics.BitmapFactory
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
import kotlin.math.min

private fun List<Double>.validBox() =
    size == 4 && all { it.isFinite() && it in 0.0..1.0 } && this[0] < this[2] && this[1] < this[3]

@Composable
fun ScreenshotPreview(bytes: ByteArray?,bbox: List<Double>?=null,lines: List<OcrLine> = emptyList(),onLine: ((String)->Unit)?=null,crop: Boolean=false) {
    val bitmap=remember(bytes) { bytes?.let { raw ->
        val bounds=BitmapFactory.Options().apply { inJustDecodeBounds=true };BitmapFactory.decodeByteArray(raw,0,raw.size,bounds)
        if(bounds.outWidth>0 && bounds.outHeight>0 && bounds.outWidth.toLong()*bounds.outHeight<=20_000_000) BitmapFactory.decodeByteArray(raw,0,raw.size) else null
    } }
    if(bitmap==null) { Text("截图预览尚未加载。",style=MaterialTheme.typography.bodySmall);return }
    val rect=if(crop && bbox?.validBox()==true) listOf((bbox[0]-.03).coerceAtLeast(0.0),(bbox[1]-.02).coerceAtLeast(0.0),(bbox[2]+.03).coerceAtMost(1.0),(bbox[3]+.02).coerceAtMost(1.0)) else listOf(0.0,0.0,1.0,1.0)
    val cropped=remember(bitmap,rect) {
        if (rect == listOf(0.0,0.0,1.0,1.0)) bitmap else {
            val x = (rect[0]*bitmap.width).toInt().coerceIn(0, bitmap.width-1)
            val y = (rect[1]*bitmap.height).toInt().coerceIn(0, bitmap.height-1)
            val w = ((rect[2]-rect[0])*bitmap.width).toInt().coerceIn(1, bitmap.width-x)
            val h = ((rect[3]-rect[1])*bitmap.height).toInt().coerceIn(1, bitmap.height-y)
            Bitmap.createBitmap(bitmap, x, y, w, h)
        }
    }
    val image=cropped.asImageBitmap();val accent=MaterialTheme.colorScheme.primary;val outline=MaterialTheme.colorScheme.tertiary
    val onLineTap by rememberUpdatedState(onLine)
    Canvas(Modifier.fillMaxWidth().height(if(crop) 140.dp else 270.dp)
        .clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surfaceContainerLow)
        .testTag("screenshot_preview").pointerInput(lines,rect) {
        if(onLineTap!=null) detectTapGestures { p ->
            val scale=min(size.width.toFloat()/cropped.width,size.height.toFloat()/cropped.height)
            val left=(size.width-cropped.width*scale)/2;val top=(size.height-cropped.height*scale)/2
            val x=rect[0]+((p.x-left)/(cropped.width*scale))*(rect[2]-rect[0]);val y=rect[1]+((p.y-top)/(cropped.height*scale))*(rect[3]-rect[1])
            lines.filter { it.bbox.validBox() && x>=it.bbox[0] && x<=it.bbox[2] && y>=it.bbox[1] && y<=it.bbox[3] }
                .minByOrNull { (it.bbox[2] - it.bbox[0]) * (it.bbox[3] - it.bbox[1]) }
                ?.let { onLineTap?.invoke(it.id) }
        }
    }) {
        val scale=min(size.width/cropped.width,size.height/cropped.height);val width=cropped.width*scale;val height=cropped.height*scale
        val left=(size.width-width)/2;val top=(size.height-height)/2
        drawImage(image,dstOffset=IntOffset(left.toInt(),top.toInt()),dstSize=IntSize(width.toInt(),height.toInt()))
        fun highlight(b: List<Double>,selected: Boolean) {
            val x=left+((b[0]-rect[0])/(rect[2]-rect[0])*width).toFloat();val y=top+((b[1]-rect[1])/(rect[3]-rect[1])*height).toFloat()
            val w=((b[2]-b[0])/(rect[2]-rect[0])*width).toFloat();val h=((b[3]-b[1])/(rect[3]-rect[1])*height).toFloat()
            drawRect(if(selected) accent else outline.copy(alpha=.35f),Offset(x,y),Size(w,h),style=Stroke(if(selected) 3.dp.toPx() else 1.dp.toPx()))
        }
        if (!crop) lines.filter { it.bbox.validBox() && it.bbox != bbox }.forEach { highlight(it.bbox,false) }
        if (bbox?.validBox() == true) highlight(bbox,true)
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
