package com.example.digitalselection.ui

import com.example.digitalselection.data.ShelfCategory
import com.example.digitalselection.data.ShelfPage
import com.example.digitalselection.data.ShelfProduct
import java.text.Normalizer
import java.util.Locale

/** Every response is bound to the exact work requested, not the latest cursor at completion. */
internal data class ShelfRequest(val serial: Long, val page: Int, val refresh: Boolean)
internal enum class ShelfNotice { None, DuplicatePage, InvalidNextPage }

internal data class ShelfLoadState(
    val categories: List<ShelfCategory> = emptyList(),
    val nextPage: Int? = null,
    val lastPage: Int = 0,
    val serial: Long = 1,
    val pending: ShelfRequest? = ShelfRequest(1, 1, false),
    val retry: ShelfRequest? = null,
    val stale: Boolean = false,
    val notice: ShelfNotice = ShelfNotice.None,
) {
    val loading get() = pending != null
    val failed get() = retry != null
    val canLoadMore get() = pending == null && retry == null && !stale && nextPage != null
    fun refresh(): ShelfLoadState = copy(
        serial = serial + 1, pending = ShelfRequest(serial + 1, 1, true), retry = null,
        nextPage = null, stale = categories.isNotEmpty(), notice = ShelfNotice.None,
    )

    fun more(): ShelfLoadState {
        if (!canLoadMore) return this
        return copy(serial = serial + 1, pending = ShelfRequest(serial + 1, nextPage!!, false),
            retry = null, notice = ShelfNotice.None)
    }

    fun retryFailed(): ShelfLoadState {
        val missing = retry ?: return this
        if (pending != null) return this
        return copy(serial = serial + 1, pending = missing.copy(serial = serial + 1), retry = null,
            notice = ShelfNotice.None)
    }

    fun fail(request: ShelfRequest): ShelfLoadState =
        if (pending != request) this else copy(pending = null, retry = request)

    // Cancellation is not a failed HTTP response. The same pending request can resume
    // when the retained shelf re-enters composition; a newer refresh invalidates it.
    fun cancel(request: ShelfRequest): ShelfLoadState =
        if (pending != request) this else copy(serial = serial + 1, pending = request.copy(serial = serial + 1))

    fun accept(request: ShelfRequest, page: ShelfPage): ShelfLoadState {
        if (pending != request) return this
        val incoming = mergeShelf(emptyList(), page.categories)
        val previousKeys = categories.flatMap { cat -> cat.products.map { cat.id to it.sku } }.toHashSet()
        val newRows = incoming.any { cat -> cat.products.any { (cat.id to it.sku) !in previousKeys } }
        val duplicate = request.page > 1 && !newRows
        val validNext = page.nextPage?.takeIf { request.page < Int.MAX_VALUE && it == request.page + 1 }
        val warning = when {
            duplicate -> ShelfNotice.DuplicatePage
            page.nextPage != null && validNext == null -> ShelfNotice.InvalidNextPage
            else -> ShelfNotice.None
        }
        return copy(
            categories = if (request.page == 1) incoming else mergeShelf(categories, incoming),
            lastPage = request.page,
            pending = null, retry = null, stale = false, notice = warning,
            nextPage = if (warning == ShelfNotice.None) validNext else null,
        )
    }
}

internal fun mergeShelf(previous: List<ShelfCategory>, page: List<ShelfCategory>): List<ShelfCategory> {
    val ordered = previous.associateByTo(linkedMapOf()) { it.id }
    page.forEach { incoming ->
        val existing = ordered[incoming.id]
        if (existing == null) {
            ordered[incoming.id] = incoming.copy(products = incoming.products.distinctBy { it.sku })
        } else if (incoming.products.isNotEmpty()) {
            val timestamps = listOfNotNull(existing.collectedAt, incoming.collectedAt)
            ordered[incoming.id] = existing.copy(products = (existing.products + incoming.products).distinctBy { it.sku },
                collectedAt = timestamps.minOrNull())
        }
    }
    return ordered.values.toList()
}

/** Preserve the existing interleaved category ordering without recreating it on each keystroke. */
internal fun shelfListing(categories: List<ShelfCategory>, categoryId: String): List<ShelfProduct> {
    categories.firstOrNull { it.id == categoryId }?.let { return it.products.distinctBy(ShelfProduct::sku) }
    val longest = categories.maxOfOrNull { it.products.size } ?: return emptyList()
    return (0 until longest).flatMap { index ->
        categories.mapNotNull { it.products.getOrNull(index) }
    }.distinctBy(ShelfProduct::sku)
}

private val brandAliases = mapOf(
    "apple" to "苹果 iphone mac macbook ipad airpods", "苹果" to "apple iphone macbook ipad airpods",
    "小米" to "xiaomi redmi 红米", "联想" to "lenovo thinkpad 小新 拯救者", "华为" to "huawei mate",
    "索尼" to "sony", "华硕" to "asus rog", "大疆" to "dji osmo", "三星" to "samsung galaxy",
)
private val splitWords = Regex("[^a-z0-9]+")
private val splitTerms = Regex("\\s+")
private fun normalizedShelfText(value: String) = Normalizer.normalize(value, Normalizer.Form.NFKC).lowercase(Locale.ROOT)

internal class ShelfSearchIndex(val items: List<ShelfProduct>) {
    private data class Entry(val item: ShelfProduct, val head: String, val searchable: String, val tokens: List<String>)
    private val index = items.map { item ->
        val head = normalizedShelfText(item.title)
        val aliases = item.brand?.let { brandAliases[normalizedShelfText(it)] }
        val searchable = normalizedShelfText(listOfNotNull(item.title, item.brand, aliases, item.sku).joinToString(" "))
        Entry(item, head, searchable, searchable.split(splitWords).filter(String::isNotEmpty))
    }

    fun search(query: String): List<ShelfProduct> {
        val terms = normalizedShelfText(query).trim().split(splitTerms).filter(String::isNotBlank)
        if (terms.isEmpty()) return items
        data class Match(val item: ShelfProduct, val score: Int)
        return index.mapNotNull { row ->
            var score = 0
            for (term in terms) {
                val part = when {
                    row.head.startsWith(term) -> 8
                    row.head.contains(term) -> 6
                    row.searchable.contains(term) -> 4
                    term.length >= 3 && term.all { it in 'a'..'z' || it in '0'..'9' } &&
                        row.tokens.any { isSubsequence(term,it) } -> 1
                    else -> 0
                }
                if (part == 0) return@mapNotNull null
                score += part
            }
            Match(row.item,score)
        }.sortedByDescending { it.score }.map { it.item }
    }
}

internal fun searchShelf(items: List<ShelfProduct>, query: String) = ShelfSearchIndex(items).search(query)

private fun isSubsequence(query: String, token: String): Boolean {
    var at=0
    for (char in token) if (query[at] == char && ++at == query.length) return true
    return false
}

// Compose uses this single minimum card width for both normal and enlarged type.
internal fun shelfMinCardWidth(fontScale: Float): Int {
    val scale = fontScale.takeIf { it.isFinite() }?.coerceIn(1f, 2f) ?: 1f
    return (156f * scale).toInt()
}
private val officialShelfImage = Regex("https://img[0-9]{1,3}\\.360buyimg\\.com/[A-Za-z0-9_./-]{5,450}")
internal fun isOfficialShelfImage(url:String) = officialShelfImage.matches(url) &&
    url.substringAfter("360buyimg.com/").split('/').none { it == "." || it == ".." || it.isBlank() }

internal val reviewDiscoveryCategories = listOf("手机","笔记本","平板","耳机","数码相机","智能手表")

/** An empty successful feed without a query is not a failed search. */
internal fun shelfEmptyMessage(query: String, selectedCategory: Boolean): String = when {
    query.isNotBlank() -> "当前已加载榜单中暂无匹配"
    selectedCategory -> "所选品类暂无可用榜单商品，可手动导入商品链接。"
    else -> "当前公开榜单暂无可用商品，可手动导入商品链接。"
}
