package com.example.digitalselection.data

import com.example.digitalselection.model.*
import com.google.gson.*
import java.math.BigDecimal

class ContractException(message: String) : IllegalArgumentException(message)

object ContractJson {
    private fun JsonObject.s(key: String): String = get(key)?.takeUnless { it.isJsonNull }?.asString
        ?: throw ContractException("接口缺少字段 $key")
    private fun JsonObject.n(key: String) = get(key)?.takeUnless { it.isJsonNull }?.asInt
        ?: throw ContractException("接口缺少字段 $key")
    private fun JsonObject.strOrNull(key: String) = get(key)?.takeUnless { it.isJsonNull }?.asString
    private fun JsonObject.arr(key: String) = getAsJsonArray(key) ?: JsonArray()
    private fun JsonObject.obj(key: String) = getAsJsonObject(key) ?: throw ContractException("接口缺少对象 $key")
    private fun number(element: JsonElement): Double = element.takeIf { it.isJsonPrimitive && it.asJsonPrimitive.isNumber }?.asDouble?.also {
        if (!it.isFinite()) throw ContractException("接口包含非有限数值")
    } ?: throw ContractException("数值必须为 JSON number")
    private fun root(raw: String) = JsonParser.parseString(raw).asJsonObject
    fun mode(raw: String): String = root(raw).obj("meta").s("data_mode").also {
        if (it !in listOf("mock", "live")) throw ContractException("无法识别数据来源类型")
    }
    private fun body(raw: String): JsonObject { mode(raw); return root(raw).obj("data") }
    private fun refs(array: JsonArray) = array.map { it.asJsonObject.let { o -> EvidenceRef(o.s("evidence_id"), o.n("version")) } }
    private fun basis(o: JsonObject): Basis = (when (o.s("kind")) {
        "evidence" -> Basis(null, refs(o.arr("refs")))
        "calculation" -> Basis("${o.s("method_id")} · ${o.s("method_version")}", refs(o.arr("input_refs")))
        "unavailable" -> Basis(null, emptyList())
        else -> throw ContractException("未知证据依据类型")
    }).also { if (o.s("kind") != "unavailable" && it.refs.isEmpty()) throw ContractException("数值缺少证据引用") }

    fun value(o: JsonObject): Value = when (o.s("kind")) {
        "number" -> Value.Number(number(o.get("value")), o.s("unit"))
        "money" -> {
            val amount = o.getAsJsonPrimitive("amount")
            if (!amount.isString || !Regex("^(0|[1-9][0-9]*)(\\.[0-9]{1,2})?$").matches(amount.asString))
                throw ContractException("金额必须是十进制字符串")
            Value.Money(BigDecimal(amount.asString), o.s("currency"))
        }
        "boolean" -> Value.Flag(o.get("value").asBoolean)
        "text" -> Value.Text(o.s("value"))
        "missing" -> Value.Missing(o.strOrNull("explanation") ?: o.s("reason"))
        else -> throw ContractException("无法识别数值类型")
    }
    private fun datum(o: JsonObject) = Datum(o.s("alternative_id"), value(o.obj("value")), basis(o.obj("basis"))).also {
        if ((it.value is Value.Missing) != (it.basis.kind == "unavailable")) throw ContractException("缺失状态与证据依据不一致")
    }
    private fun alternative(o: JsonObject): Alternative {
        val item = o.arr("items").firstOrNull()?.asJsonObject
        return Alternative(o.s("alternative_id"), o.s("label"), item?.strOrNull("product_id") ?: "", item?.strOrNull("variant_id"))
    }
    private fun runObject(o: JsonObject) = Run(o.s("run_id"), o.s("task_id"), o.n("task_revision"), o.s("state"), o.s("stage"),
        o.strOrNull("result_id"), o.get("poll_after_ms")?.asLong ?: 500L,
        o.arr("confirmations").map { it.asJsonObject.let { c -> Confirmation(c.s("message"), c.arr("candidate_product_ids").map(JsonElement::getAsString)) } },
        o.arr("issues").map { it.asJsonObject.s("message") })

    fun task(raw: String): Task = body(raw).let { Task(it.s("task_id"), it.n("revision"), runObject(it.obj("active_run")),
        it.strOrNull("latest_result_id"), it.get("result_is_current")?.asBoolean ?: false,
        it.getAsJsonObject("constraints")?.get("budget")?.takeIf(JsonElement::isJsonObject)?.asJsonObject?.strOrNull("amount"), it.arr("source_documents").map { item -> item.asJsonObject.let { s -> SourceDocument(s.s("document_id"), s.strOrNull("source_url"), s.strOrNull("platform_key"), s.s("fetch_status"), s.s("message"), s.strOrNull("external_id"), s.strOrNull("title"), s.strOrNull("collected_at"), s.strOrNull("origin") ?: "user_input", s.strOrNull("asset_id"), s.get("ocr_revision")?.takeUnless { it.isJsonNull }?.asInt) } }, mode(raw),
        it.arr("inputs").mapIndexed { index, element ->
            val input = element.asJsonObject
            val payload = input.obj("payload")
            val label = when (input.s("kind")) {
                "link" -> payload.strOrNull("shared_title") ?: payload.strOrNull("url") ?: "链接"
                "query", "text" -> payload.strOrNull("text") ?: "文本"
                "asset_ref" -> "商品或测评截图"
                else -> "已选商品资料"
            }
            ComparisonInput(index, label)
        }) }
    fun run(raw: String) = runObject(body(raw))
    fun product(raw: String): Product = body(raw).let { Product(it.s("product_id"), it.s("model") + (it.arr("variants").firstOrNull()?.asJsonObject?.strOrNull("label")?.let { scope -> " · $scope" } ?: ""), it.arr("variants").firstOrNull()?.asJsonObject?.strOrNull("variant_id")) }

    fun result(raw: String): AnalysisResult {
        val o = body(raw)
        if (o.n("schema_version") != 1) throw ContractException("结果格式版本暂不支持")
        val alternatives = o.arr("alternatives").map { alternative(it.asJsonObject) }
        val allowed = alternatives.map { it.id }.toSet()
        val declared = refs(o.arr("evidence_refs")).toSet()
        fun checked(d: Datum): Datum {
            if (d.alternativeId !in allowed || !declared.containsAll(d.basis.refs)) throw ContractException("结果引用与方案不一致")
            return d
        }
        val blocks = o.arr("blocks").map { item ->
            val b = item.asJsonObject
            val id = b.s("block_id"); val title = b.s("title")
            when (b.s("type")) {
                "summary" -> ResultBlock.Summary(id, title, b.arr("claims").map { it.asJsonObject.s("text") },
                    b.arr("claims").flatMap { refs(it.asJsonObject.arr("evidence_refs")) }.distinct())
                "metric_comparison" -> {
                    val unit = b.s("unit")
                    val data = b.arr("data").map { checked(datum(it.asJsonObject)) }
                    for (d in data) {
                        val actual = when (val v = d.value) { is Value.Number -> v.unit; is Value.Money -> v.currency; is Value.Missing -> unit; else -> throw ContractException("指标图收到非数值数据") }
                        if (actual != unit) throw ContractException("指标图单位不一致，停止绘制")
                    }
                    ResultBlock.Metric(id, title, b.s("metric_id"), unit, b.s("comparability"), b.s("conditions_note"), data)
                }
                "series_chart" -> {
                    val series = b.arr("series").map { element ->
                        val line = element.asJsonObject
                        val points = line.arr("points").map { it.asJsonObject.let { p -> Point(number(p.get("x")), p.get("y")?.takeUnless(JsonElement::isJsonNull)?.let(::number)) } }
                        if (points.zipWithNext().any { (a, z) -> a.x >= z.x }) throw ContractException("曲线横坐标未按顺序排列")
                        val basis = basis(line.obj("basis"))
                        val aid = line.s("alternative_id")
                        if (aid !in allowed || !declared.containsAll(basis.refs)) throw ContractException("曲线证据引用不一致")
                        Series(aid, points, basis)
                    }
                    ResultBlock.Curve(id, title, b.obj("x_axis").s("label"), b.obj("x_axis").s("unit"), b.obj("y_axis").s("label"), b.obj("y_axis").s("unit"), b.s("comparability"), b.s("conditions_note"), series,
                        b.strOrNull("metric_id").orEmpty())
                }
                "capability_matrix" -> ResultBlock.Matrix(id, title, b.arr("rows").map { it.asJsonObject.let { row ->
                    MatrixRow(row.s("label"), row.arr("cells").map { c -> checked(datum(c.asJsonObject)) }, row.strOrNull("capability_id").orEmpty())
                } })
                "evidence_issues" -> ResultBlock.Issues(id, title, b.arr("issues").map { it.asJsonObject.s("message") })
                else -> ResultBlock.Unsupported(id, title)
            }
        }
        return AnalysisResult(o.s("result_id"), o.s("task_id"), o.n("task_revision"), o.s("run_id"), mode(raw), o.s("quality") == "partial", alternatives, blocks, declared)
    }

    fun evidence(raw: String): Evidence = evidenceObject(body(raw))
    private fun evidenceObject(o: JsonObject): Evidence {
        val source = o.obj("source"); val v = o.obj("value")
        val type = v.s("kind")
        val location = source.getAsJsonObject("locator")?.let {
            when (it.strOrNull("kind")) { "video" -> "视频位置 ${it.get("timestamp_ms").asLong} ms"; "image" -> "图片第 ${it.get("page")?.asInt ?: 1} 页"; else -> it.strOrNull("section") ?: "" }
        } ?: "用户文字材料"
        return Evidence(o.s("evidence_id"), o.n("version"), o.s("metric_id"), if (type == "series") null else value(v),
            if (type == "series") "原始序列：${v.arr("points").size()} 个采样点（保留缺失值）" else "",
            o.arr("conditions").map { it.asJsonObject.let { c -> "${c.s("label")}：${value(c.obj("value")).display()}" } },
            source.strOrNull("title") ?: if (source.s("kind") == "asset") "用户图片材料" else "用户提供",
            source.strOrNull("url"), location, o.s("evidence_type"), o.s("extraction_status"),
            o.arr("conditions").associate { it.asJsonObject.let { c -> c.s("key") to value(c.obj("value")).display() } }, source.strOrNull("collected_at"), source.strOrNull("asset_id"), source.getAsJsonObject("locator")?.getAsJsonArray("bbox")?.map { it.asDouble })
    }

    fun auditTriage(raw: String): AuditTriageReport {
        if (mode(raw) != "live") throw ContractException("辅助核查来源不正确")
        val data = body(raw)
        val pairs = data.getAsJsonArray("items") ?: throw ContractException("缺少辅助核查条目")
        if (pairs.size() > 12) throw ContractException("辅助核查条目超出范围")
        val items = pairs.map { element ->
            val item = element.asJsonObject
            val evidence = refs(item.arr("evidence_refs"))
            val products = item.arr("products").map { it.asString }
            val priority = item.s("review_priority")
            val prediction = item.s("model_label")
            if (evidence.size != 2 || evidence.distinct().size != 2 ||
                evidence.any { it.version < 1 } || products.size != 2 ||
                priority !in setOf("conditions_differ", "verify_conditions", "standard") ||
                prediction !in setOf("comparable", "not_comparable", "insufficient", "abstain")) {
                throw ContractException("辅助核查条目无效")
            }
            TriagePair(item.s("metric_id"), evidence, products, priority, prediction)
        }
        return AuditTriageReport(data.s("task_id"), data.s("result_id"), data.s("model_id"),
            items, data.get("truncated").asBoolean)
    }

    fun audit(raw:String): EvidenceAuditReport {
        if(mode(raw)!="live") throw ContractException("核对记录来源不正确")
        val o=body(raw)
        val groups=o.arr("groups").map { entry -> val g=entry.asJsonObject
            val state=g.s("status");if(state !in listOf("comparable","reference_only","conflict","missing")) throw ContractException("未知核对状态")
            val context=g.obj("conditions");val labels=mapOf("publisher" to "媒体","test_protocol" to "测试项目","system_version" to "系统","anc" to "降噪状态","price_kind" to "价格类型")
            AuditGroupView(g.s("title"),state,g.arr("reasons").map { it.asString },labels.mapNotNull { (k,label) -> context.strOrNull(k)?.let { "$label：$it" } },g.arr("missing_alternative_ids").map { it.asString },
                g.arr("records").map { r -> val row=r.asJsonObject;val v=row.obj("value");val ref=row.obj("evidence_ref")
                    AuditRecordView(row.s("alternative_id"),EvidenceRef(ref.s("evidence_id"),ref.n("version")),if(v.s("kind")=="series") "${v.arr("points").size()}个原始曲线点" else value(v).display(),row.get("unit_converted").asBoolean)
                }, g.strOrNull("metric_id").orEmpty(),
                context.keySet().filter { it in setOf("price_kind", "quote_kind", "test_protocol", "system_version", "sound_level", "anc", "charger_power_w", "codec") }
                    .mapNotNull { key -> context.strOrNull(key)?.let { key to it } }.toMap())
        }
        return EvidenceAuditReport(o.s("task_id"),o.s("run_id"),o.n("task_revision"),o.s("result_id"),o.obj("counts").entrySet().associate { it.key to it.value.asInt },groups,o.arr("actions").map { it.asJsonObject.let { a -> AuditActionView(a.s("kind"),a.s("message")) } })
    }

    fun videos(raw: String): VideoReport {
        if (mode(raw) != "live") throw ContractException("视频资料必须来自真实接口")
        val o = body(raw)
        return VideoReport(o.s("task_id"),o.s("run_id"),o.n("task_revision"),o.arr("videos").map { item ->
            val r=item.asJsonObject;val v=r.obj("video")
            if (v.s("analysis_status") != "metadata_only" || v.get("measurement_extracted")?.asBoolean != false) throw ContractException("视频分析状态暂不支持")
            val url=r.s("source_url")
            if (!url.startsWith("https://www.bilibili.com/video/") || !Regex("BV[A-Za-z0-9]{10}").matches(v.s("bvid"))) throw ContractException("视频来源格式不可用")
            val parts = v.arr("parts").map { item ->
                val part = item.asJsonObject
                VideoPart(part.n("page"), part.strOrNull("cid")?.toLongOrNull()?.takeIf { it > 0 }, part.n("duration_seconds"))
            }
            VideoSource(r.s("document_id"),r.arr("target_product_ids").map(JsonElement::getAsString),v.s("bvid"),v.s("title"),v.s("uploader_name"),v.s("uploader_id"),
                v.strOrNull("publisher"),v.s("publisher_identity_basis"),v.strOrNull("published_at"),r.s("collected_at"),url,v.n("duration_seconds"),parts.size,v.s("subtitle_status"),v.strOrNull("cover_url"),parts)
        })
    }

    fun prices(raw: String): PriceReport {
        if (mode(raw) != "live") throw ContractException("报价必须来自真实资料接口")
        val o = body(raw)
        return PriceReport(o.s("task_id"), o.s("run_id"), o.n("task_revision"), o.arr("quotes").map { item ->
            val q = item.asJsonObject
            if (q.s("quote_kind") !in listOf("public_listing", "screenshot_claim", "official_store") || q.get("checkout_verified")?.asBoolean != false) throw ContractException("无法识别报价性质")
            val money = value(JsonObject().apply { addProperty("kind", "money"); add("amount", q.get("amount")); add("currency", q.get("currency")) }) as Value.Money
            if (!Regex("[A-Z]{3}").matches(money.currency)) throw ContractException("报价币种无效")
            val selection = q.s("selection")
            if (selection !in listOf("single_offer", "ambiguous_offer", "sku_mismatch", "invalid_validity", "expired", "screenshot_confirmed", "not_total_price", "unknown_terms")) throw ContractException("报价适用状态无法识别")
            val freshness = q.s("freshness")
            if (freshness !in listOf("fresh_snapshot", "stale_snapshot", "image_capture_time_unknown")) throw ContractException("报价时效状态无法识别")
            PriceQuote(q.s("quote_key"), money.amount, money.currency, q.strOrNull("product_id"), q.s("document_id"), q.strOrNull("listing_sku"),
                q.strOrNull("seller"), q.strOrNull("market"), q.strOrNull("availability"), q.strOrNull("valid_until"), selection,
                q.s("collected_at"), freshness, q.strOrNull("source_url"), refs(q.arr("evidence_refs")), q.strOrNull("asset_id"), q.get("ocr_revision")?.takeUnless { it.isJsonNull }?.asInt, q.s("quote_kind"), q.strOrNull("configuration"))
        }, o.arr("notices").map(JsonElement::getAsString))
    }

    fun reviews(raw: String): ReviewReport {
        if (mode(raw) != "live") throw ContractException("测评必须来自真实资料接口")
        val o = body(raw)
        return ReviewReport(o.s("task_id"), o.s("run_id"), o.n("task_revision"), o.arr("measurements").map { item ->
            val r = item.asJsonObject
            val evidence = evidenceObject(r.obj("evidence"))
            if (evidence.evidenceType != "media_report") throw ContractException("测评资料类型不匹配")
            ReviewMeasurement(r.arr("target_product_ids").map(JsonElement::getAsString), evidence)
        }, o.arr("notices").map(JsonElement::getAsString))
    }

    fun constraints(budget: String?, query: String) = JsonObject().apply {
        if (budget != null) add("budget", JsonObject().apply { addProperty("amount", budget); addProperty("currency", "CNY"); addProperty("basis", "total_purchase") })
        add("use_cases", JsonArray().apply { if (query.isNotBlank()) add(query.take(300)) })
    }
    fun createBody(query: String, budget: String?, incoming: IncomingShare? = null) = JsonObject().apply {
        add("inputs", JsonArray().apply {
            incoming?.let(::sharedLink)?.let(::add)
            add(JsonObject().apply {
            addProperty("kind", "query"); addProperty("entry", "search")
            add("payload", JsonObject().apply { addProperty("text", query.ifBlank { incoming?.title?.takeIf { it.isNotBlank() } ?: "请识别分享的产品" }) })
        }) })
        add("constraints", constraints(budget, query))
    }.toString()
    fun sharedInputs(share: IncomingShare): String {
        val link = sharedLink(share) ?: return appendBody(share.query)
        return JsonObject().apply {
            add("inputs", JsonArray().apply { add(link) })
            if (share.origin == "catalog") addProperty("add_to_comparison", true)
        }.toString()
    }

    fun comparisonRemoval(alternativeId: String?, inputIndex: Int?) = JsonObject().apply {
        alternativeId?.let { addProperty("alternative_id", it) }
        inputIndex?.let { addProperty("input_index", it) }
    }.toString()

    private fun sharedLink(share: IncomingShare): JsonObject? = share.url?.let { url ->
        JsonObject().apply {
            addProperty("kind", "link")
            addProperty("entry", if (share.origin == "clipboard") "upload" else "share")
            add("payload", JsonObject().apply {
                addProperty("url", url)
                share.title.takeIf(String::isNotBlank)?.let { addProperty("shared_title", it.take(300)) }
            })
        }
    }

    fun appendBody(text: String, productQuery: Boolean = false) = JsonObject().apply { add("inputs", JsonArray().apply { add(JsonObject().apply {
        addProperty("kind", if (productQuery) "query" else "text")
        addProperty("entry", if (productQuery) "search" else "upload")
        add("payload", JsonObject().apply { addProperty("text", text.trim()) })
    }) }) }.toString()
    fun budgetBody(budget: String?, query: String) = JsonObject().apply { add("constraints", constraints(budget, query)) }.toString()
    fun confirmationBody(product: Product) = JsonObject().apply { add("alternatives", JsonArray().apply { add(JsonObject().apply {
        addProperty("alternative_id", "alternative_${product.id}"); addProperty("label", product.label)
        add("items", JsonArray().apply { add(JsonObject().apply { addProperty("product_id", product.id); product.variantId?.let { addProperty("variant_id", it) }; addProperty("quantity", 1) }) })
    }) }) }.toString()
}
