package com.example.digitalselection.data

import com.example.digitalselection.model.*
import com.google.gson.*

object AgentJson {
    private fun data(raw:String):JsonObject {
        val root=JsonParser.parseString(raw).asJsonObject
        if(root.getAsJsonObject("meta").get("data_mode").asString!="live") throw ContractException("Agent仅支持真实分析模式")
        return root.getAsJsonObject("data")
    }
    private fun info(d:JsonObject)=AgentModelInfo(d.get("ready").asBoolean,d.get("provider").asString,d.get("model").asString,d.get("inference_location").asString)
    fun model(raw:String)=info(data(raw))
    private fun counts(d:JsonObject)=d.entrySet().associate { it.key to it.value.asInt.also { v->if(v<0) throw ContractException("Agent额度字段无效") } }
    fun job(raw:String):AgentJob {
        val d=data(raw);val state=d.get("state").asString
        if(state !in setOf("queued","running","completed","needs_input","cancelled","superseded","budget_exhausted","failed")) throw ContractException("Agent状态无效")
        val events=d.getAsJsonArray("events").map { e->e.asJsonObject.let { AgentEventView(it.get("sequence").asInt,it.get("tool").asString,it.get("status").asString,it.get("message").asString) } }
        if(events.map { it.sequence } != (1..events.size).toList()) throw ContractException("Agent记录顺序无效")
        val mode = d.get("mode")?.asString ?: "audit"
        if (mode !in setOf("audit", "purchase")) throw ContractException("未知 Agent 模式")
        val resultId = d.get("current_result_id").asString
        val revision = d.get("expected_revision")?.takeUnless { it.isJsonNull }?.asString?.toIntOrNull()
        val runId = d.get("expected_run_id")?.takeUnless { it.isJsonNull }?.asString
        if (mode == "purchase" && (revision == null || revision < 1 || runId.isNullOrBlank() || resultId.isBlank()))
            throw ContractException("选购任务缺少当前版本")
        val shopping = d.get("shopping")?.takeUnless { it.isJsonNull }?.let {
            if (mode != "purchase") throw ContractException("当前任务不应包含选购建议")
            parseShopping(it.asJsonObject, resultId)
        }
        val previous = d.get("previous_job_id")?.takeUnless { it.isJsonNull }?.asString
        val continuation = try { d.get("continuation")?.takeUnless { it.isJsonNull }?.asJsonObject?.let { turn ->
            val statuses = setOf("recommend","tradeoff","insufficient","no_match","clarify")
            val from = turn.get("previous_job_id").asString
            val statusBefore = turn.get("previous_status").asString
            val statusAfter = turn.get("current_status").asString
            require(mode=="purchase" && shopping!=null && from==previous && from.isNotBlank())
            require(statusBefore in statuses && statusAfter==shopping.status && turn.get("current_result_id").asString==resultId)
            val changes=turn.getAsJsonArray("changes").map { item ->
                val change=item.asJsonObject
                val field=change.get("field").asString
                require(field in setOf("budget","min_storage_gb","min_ram_gb","max_weight_g","priorities","excluded"))
                fun side(name:String) = change.get(name)?.takeUnless { it.isJsonNull }?.asJsonPrimitive?.also { require(it.isString) }?.asString
                val before=side("before"); val after=side("after")
                require(before!=after)
                if(field in setOf("priorities","excluded")) require(listOfNotNull(before,after).all { shoppingFields.containsAll(it.split(",")) })
                IntentChange(field,before,after)
            }
            require(changes.map { it.field }.distinct().size==changes.size)
            val pending=turn.getAsJsonPrimitive("clarification_pending")
            require(pending.isBoolean && pending.asBoolean==(shopping.status=="clarify" || shopping.intent.clarifications.isNotEmpty()))
            ShoppingContinuation(from,statusBefore,statusAfter,resultId,changes,pending.asBoolean)
        } } catch (_:Exception) { throw ContractException("多轮条件与当前建议版本不匹配") }
        return AgentJob(d.get("job_id").asString,d.get("task_id").asString,state,d.get("base_result_id").asString,resultId,
            d.get("goal").asString,info(d.getAsJsonObject("model")),counts(d.getAsJsonObject("usage")),counts(d.getAsJsonObject("limits")),
            events,d.getAsJsonArray("requests").map { it.asString },d.get("stop_reason")?.takeUnless { it.isJsonNull }?.asString,
            mode, revision, runId, shopping, d.get("updated_at")?.takeUnless { it.isJsonNull }?.asString, previous, continuation)
    }
    fun startBody(resultId:String,goal:String,quick:Boolean,purchase:Boolean=false,
                  confirmedQuotes:List<AgentQuote> = emptyList(), previousJobId:String? = null):String=JsonObject().apply {
        addProperty("result_id",resultId);addProperty("goal",goal)
        if (purchase) addProperty("mode", "purchase")
        previousJobId?.let {
            require(purchase && it.matches(Regex("^[A-Za-z][A-Za-z0-9_-]{0,95}$")))
            addProperty("previous_job_id", it)
        }
        if (confirmedQuotes.isNotEmpty()) {
            require(purchase && confirmedQuotes.size <= 6 &&
                confirmedQuotes.map { it.alternativeId }.distinct().size == confirmedQuotes.size)
            add("jd_quotes", JsonArray().apply {
                for (quote in confirmedQuotes) add(JsonObject().apply {
                    addProperty("alternative_id", quote.alternativeId)
                    addProperty("product_id", quote.productId)
                    addProperty("variant_id", quote.variantId)
                    addProperty("amount", quote.amount)
                    addProperty("kind", quote.kind)
                    addProperty("observed_at", quote.observedAt)
                    addProperty("storage_gb", quote.storageGb)
                    addProperty("ram_gb", quote.ramGb)
                    addProperty("confirmed", true)
                })
            })
        }
        add("limits",JsonObject().apply { addProperty("model_calls",if(quick)3 else 5);addProperty("tool_calls",if(quick)4 else 6);addProperty("seconds",if(quick)90 else 180);addProperty("source_reads",if(quick)2 else 4) })
    }.toString()
}
