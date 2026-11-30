package com.example.digitalselection.data

import com.example.digitalselection.model.*
import com.google.gson.JsonObject
import com.google.gson.JsonParser

internal data class JdAuthorizationStart(val attempt: String, val authorizeUrl: String)

data class ShelfProduct(val sku: String, val title: String, val url: String, val image: String?, val brand: String? = null)
data class ShelfPage(val categories: List<ShelfCategory>, val nextPage: Int?)
data class ShelfCategory(val id: String, val label: String, val origin: String, val collectedAt: String?, val products: List<ShelfProduct>)
data class PublicClip(val bvid: String, val title: String, val author: String, val seconds: Int, val cover: String?, val parts: List<VideoPart>, val baseline: Boolean = false, val publishedAt: String? = null)
data class PublicVideoShelf(val keyword: String, val origin: String, val status: String, val rankMode: String, val clips: List<PublicClip>, val collectedAt: String? = null)

internal object StorefrontJson {
    private fun envelope(raw: String): JsonObject {
        val root = JsonParser.parseString(raw).asJsonObject
        require(root.getAsJsonObject("meta").get("data_mode").asString == "live")
        return root.getAsJsonObject("data")
    }
    private fun JsonObject.string(key: String) = get(key)?.takeUnless { it.isJsonNull }?.asString.orEmpty()
    private fun JsonObject.optional(key: String) = string(key).takeIf(String::isNotBlank)
    private val sku = Regex("[0-9]{6,16}")
    private val bvid = Regex("BV[A-Za-z0-9]{10}")

    fun jdAuthorizationStart(raw: String): JdAuthorizationStart {
        val data = envelope(raw)
        return JdAuthorizationStart(data.string("attempt"), data.string("authorize_url"))
    }

    fun jdAuthorizationStatus(raw: String): String = envelope(raw).string("status")

    fun catalog(raw: String): List<ShelfCategory> = catalogPage(raw).categories

    fun catalogPage(raw: String): ShelfPage {
        val data = envelope(raw)
        val categories = data.getAsJsonArray("categories").map { element ->
        val row = element.asJsonObject
        val items = row.getAsJsonArray("products").mapNotNull { entry ->
            val item = entry.asJsonObject
            val number = item.string("sku")
            val url = item.string("url")
            if (!sku.matches(number) || url != "https://item.jd.com/$number.html" || item.string("title").isBlank()) null
            else ShelfProduct(number, item.string("title"), url, item.optional("image_url"), item.optional("brand"))
        }.distinctBy { it.sku }
        ShelfCategory(row.string("id"), row.string("label"), row.string("source_url"), row.optional("collected_at"), items)
        }.distinctBy { it.id }
        return ShelfPage(categories, data.get("next_page")?.takeUnless { it.isJsonNull }?.asInt?.takeIf { it > 1 })
    }

    fun purchaseAdvice(raw: String, expectedResult: String, expectedPriority: String): AgentPurchaseAdvice {
        val value = envelope(raw)
        require(value.string("result_id") == expectedResult && value.string("priority") == expectedPriority)
        val reason = value.get("reason")?.takeUnless { it.isJsonNull }?.asJsonObject?.let { item ->
            val refs = item.purchaseRefs()
            require(refs.isNotEmpty())
            AgentPurchaseReason(item.string("title"), item.string("detail"), item.string("caveat"),
                refs, item.string("kind"), item.string("metric"), item.optional("dimension_id"), item.optional("narrative"))
        }
        val dimensions = value.getAsJsonArray("dimensions")?.map { it.asJsonObject.dimension() }.orEmpty()
            .filter { it.priority == expectedPriority }
        val check = value.get("next_check")?.takeUnless { it.isJsonNull }?.asJsonObject?.let {
            PurchaseCheck(it.string("source"), it.string("message"), it.purchaseRefs())
        }
        return AgentPurchaseAdvice(expectedResult, expectedPriority, value.string("status"),
            value.optional("model"), value.string("message"), reason, dimensions, check,
            value.get("tradeoff")?.takeUnless { it.isJsonNull }?.asJsonObject?.let {
                requested -> requested.dimension().takeIf { it.priority != expectedPriority }
            }, value.optional("inspected_dimension_id"))
    }

    private fun JsonObject.purchaseRef() = EvidenceRef(string("evidence_id"), get("version").asInt).also {
        require(it.id.isNotBlank() && it.version >= 1)
    }

    private fun JsonObject.purchaseRefs() = getAsJsonArray("evidence_refs").map { it.asJsonObject.purchaseRef() }

    private fun JsonObject.dimension(): PurchaseDimension {
        val points = getAsJsonArray("points").map { entry ->
            val p = entry.asJsonObject
            val amount = p.get("value").asDouble
            require(amount.isFinite())
            PurchasePoint(p.string("alternative_id"), p.string("label"), amount, p.string("display"),
                p.getAsJsonObject("evidence_ref").purchaseRef(), p.optional("context"))
        }
        require(points.size >= 2 && points.map { it.alternativeId }.distinct().size == points.size)
        return PurchaseDimension(string("id"), string("metric"), optional("winner_id"), string("gap"),
            string("unit"), points, get("larger_is_better").asBoolean, string("priority"),
            optional("display_mode") ?: "verified", optional("note"))
    }

    fun videoShelf(raw: String): PublicVideoShelf {
        val root = envelope(raw)
        val videos = root.getAsJsonArray("videos").mapNotNull { entry ->
            val it = entry.asJsonObject
            val id = it.string("bvid")
            if (!bvid.matches(id) || it.string("title").isBlank()) return@mapNotNull null
            val parts = it.getAsJsonArray("parts").map { part ->
                val data = part.asJsonObject
                VideoPart(data.get("page").asInt, data.string("cid").toLongOrNull()?.takeIf { cid -> cid > 0 },
                    data.get("duration_seconds").asInt)
            }.filter { part -> part.page in 1..30 }
            PublicClip(id, it.string("title"), it.string("uploader_name"),
                it.get("duration_seconds").asInt.coerceAtLeast(0), it.optional("cover_url"), parts,
                it.string("uploader_id") == "367877" && it.string("publisher_identity_basis") == "matched_account_id", it.optional("published_at"))
        }.distinctBy { it.bvid }
        return PublicVideoShelf(root.string("keyword"), root.string("source_url"), root.string("status"), root.string("rank_mode"), videos, root.optional("collected_at"))
    }
}
