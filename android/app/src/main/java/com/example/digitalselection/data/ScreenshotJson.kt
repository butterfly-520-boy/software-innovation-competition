package com.example.digitalselection.data

import com.example.digitalselection.model.*
import com.google.gson.*

object ScreenshotJson {
    private fun JsonObject.str(k: String)=get(k)?.takeUnless { it.isJsonNull }?.asString
    private fun JsonObject.array(k: String)=getAsJsonArray(k) ?: JsonArray()
    private fun JsonObject.required(k: String)=str(k) ?: throw ContractException("截图接口缺少字段 $k")
    fun report(raw: String): ScreenshotReport {
        val root=JsonParser.parseString(raw).asJsonObject
        if(root.getAsJsonObject("meta").required("data_mode")!="live") throw ContractException("截图识别必须使用真实接口")
        val o=root.getAsJsonObject("data")
        if(o.required("inference_location")!="local_backend_cpu" || !o.get("inference_offline").asBoolean) throw ContractException("暂不支持该截图识别方式")
        val lines=o.array("lines").map { e -> val l=e.asJsonObject;val box=l.array("bbox").map { it.asDouble }
            if(box.size!=4 || box.any { !it.isFinite() || it<0 || it>1 } || box[0]>=box[2] || box[1]>=box[3]) throw ContractException("截图文字坐标不正确")
            OcrLine(l.required("line_id"),l.required("text"),l.get("confidence").asDouble,box)
        }
        val candidates=o.array("candidates").map { e -> val c=e.asJsonObject
            OcrCandidate(c.required("candidate_id"),c.required("line_id"),c.required("amount"),c.str("currency"),c.required("price_kind"),c.required("context"),c.get("confidence").asDouble)
        }
        val review=o.get("review")?.takeIf { it.isJsonObject }?.asJsonObject?.let { r ->
            ScreenshotReview(r.required("model_text"),r.str("amount"),r.required("currency"),r.required("price_kind"),r.str("price_line_id"),r.str("conditions_text").orEmpty(),r.str("target_product_id"))
        }
        return ScreenshotReport(o.required("asset_id"),o.get("revision").asInt,o.required("state"),o.get("image_width").asInt,o.get("image_height").asInt,
            lines,candidates,o.str("suggested_model_text").orEmpty(),o.str("model_line_id"),o.required("model_version"),o.array("notices").map { it.asString },
            o.array("matching_products").map { it.asJsonObject.let { p -> OcrTarget(p.required("product_id"),p.required("label"),p.required("match")) } },review)
    }
    fun reviewBody(revision: Int,value: ScreenshotReview)=JsonObject().apply {
        addProperty("expected_ocr_revision",revision);addProperty("model_text",value.modelText);addProperty("amount",value.amount)
        addProperty("currency",value.currency);addProperty("price_kind",value.kind);addProperty("price_line_id",value.priceLineId)
        addProperty("conditions_text",value.conditions);addProperty("target_product_id",value.targetId)
    }.toString()
    fun input(asset: String,revision: Int)=JsonObject().apply {
        addProperty("kind","asset_ref");addProperty("entry","upload");add("payload",JsonObject().apply { addProperty("asset_id",asset);addProperty("ocr_revision",revision) })
    }
    fun taskBody(asset: String,revision: Int)=JsonObject().apply { add("inputs",JsonArray().apply { add(input(asset,revision)) }) }.toString()
}
