package com.example.digitalselection.data

import com.example.digitalselection.model.*
import com.google.gson.JsonObject

private val priorities = setOf("price","carry","charging","battery","storage","ram")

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
                require(facts.size <= 6)
                ShoppingRow(text("alternative_id"), text("label"), choice("state", setOf("eligible","pending","excluded")),
                    texts("reasons"),facts)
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
        require(gaps.size <= 36 && gaps.all { it.alternativeId in ids })
        val status = data.choice("status",setOf("recommend","tradeoff","insufficient","no_match","clarify"))
        require(status != "recommend" || rows.any { it.state == "eligible" })
        return ShoppingDecision(resultId, intent, status, data.text("summary"),
            data.text("tradeoff"),rows,gaps,data.text("follow_up"))
    } catch (_: Exception) {
        throw ContractException("选购建议的字段或引用与结果不一致，请重新核查。")
    }
}
