package com.example.digitalselection.data

import com.example.digitalselection.model.*
import com.google.gson.JsonObject

internal val shoppingFields = setOf("price","carry","charging","battery","storage","ram","cpu_efficiency","gpu_efficiency",
    "display_refresh","display_sdr","display_density","camera_readout","camera_burst","memory_bandwidth")
private val priorities = shoppingFields

internal fun parseShopping(data: JsonObject, resultId: String): ShoppingDecision {
    try {
        fun JsonObject.text(key: String): String = getAsJsonPrimitive(key).also { require(it.isString) }.asString
        fun JsonObject.choice(key: String, options: Set<String>) = text(key).also { require(it in options) }
        fun JsonObject.texts(key: String) = getAsJsonArray(key).map { value ->
            require(value.asJsonPrimitive.isString)
            value.asString
        }
        fun JsonObject.optionalInt(key: String) = get(key)?.takeUnless { it.isJsonNull }?.let {
            require(it.asJsonPrimitive.isNumber)
            it.asString.toInt().also { value -> require(value > 0) }
        }
        require(data.text("result_id") == resultId)
        val intent = with(data.getAsJsonObject("intent")) {
            val included = texts("priorities")
            val excluded = texts("excluded")
            require(priorities.containsAll(included + excluded))
            require((included + excluded).distinct().size == included.size + excluded.size)
            val budget = get("budget")?.takeUnless { it.isJsonNull }?.let {
                requireNotNull(parseBudget(text("budget")))
            }
            ShoppingIntent(budget, optionalInt("min_storage_gb"), optionalInt("min_ram_gb"), optionalInt("max_weight_g"),
                included, excluded, texts("clarifications"), choice("interpretation", setOf("rules","model_assisted")))
        }
        val rows = data.getAsJsonArray("rows").map { row ->
            with(row.asJsonObject) {
                val facts = getAsJsonArray("facts").map { value ->
                    val fact = value.asJsonObject
                    val refs = fact.getAsJsonArray("evidence_refs").map { raw ->
                        val ref = raw.asJsonObject
                        val id = ref.text("evidence_id")
                        val version = requireNotNull(ref.optionalInt("version"))
                        require(id.isNotBlank() && version > 0)
                        EvidenceRef(id, version)
                    }
                    require(refs.isNotEmpty())
                    ShoppingFact(fact.choice("field", priorities), fact.text("display"), refs.distinct())
                }
                require(facts.size <= 14)
                val jd = get("jd_quote")?.takeUnless { it.isJsonNull }?.asJsonObject?.let { raw ->
                    with(raw) {
                        val confirmation = getAsJsonPrimitive("confirmed")
                        require(confirmation.isBoolean && confirmation.asBoolean)
                        val quote = AgentQuote(text("alternative_id"), text("product_id"),
                            get("variant_id")?.takeUnless { it.isJsonNull }?.let { text("variant_id") },
                            text("amount"), text("kind"), text("observed_at"),
                            requireNotNull(optionalInt("storage_gb")), optionalInt("ram_gb"))
                        AgentQuoteReview(quote, choice("status", setOf("usable","conditional","expired","unverified")), text("note"))
                    }
                }
                require(jd == null || jd.quote.alternativeId == text("alternative_id"))
                ShoppingRow(text("alternative_id"), text("label"), choice("state", setOf("eligible","pending","excluded")),
                    texts("reasons"),facts,jd)
            }
        }
        val gaps = data.getAsJsonArray("gaps").map { raw ->
            with(raw.asJsonObject) {
                ShoppingGap(text("alternative_id"), choice("field", priorities),
                    choice("action", setOf("official","media","price","ask")), text("message"))
            }
        }
        val ids = rows.map { it.alternativeId }.toSet()
        require(rows.size <= 6 && ids.size == rows.size && ids.none { it.isBlank() })
        require(gaps.size <= 84 && gaps.all { it.alternativeId in ids })
        val status = data.choice("status",setOf("recommend","tradeoff","insufficient","no_match","clarify"))
        require(status != "recommend" || rows.any { it.state == "eligible" })
        val source = data.get("explanation_source")?.let { data.choice("explanation_source",setOf("rules","model_selected")) } ?: "rules"
        val explain = data.getAsJsonArray("explanation_evidence_refs")?.map { item ->
            val ref=item.asJsonObject
            EvidenceRef(ref.text("evidence_id"), requireNotNull(ref.optionalInt("version"))).also { require(it.id.isNotBlank()) }
        }.orEmpty()
        require(explain.size <= 84 && rows.flatMap { it.facts }.flatMap { it.refs }.containsAll(explain))
        require(source != "model_selected" || explain.isNotEmpty())
        return ShoppingDecision(resultId, intent, status, data.text("summary"),
            data.text("tradeoff"),rows,gaps,data.text("follow_up"),source,explain)
    } catch (_: Exception) {
        throw ContractException("选购建议的字段或引用与结果不一致，请重新核查。")
    }
}
