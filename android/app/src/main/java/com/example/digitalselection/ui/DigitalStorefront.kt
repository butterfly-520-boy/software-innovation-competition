package com.example.digitalselection.ui

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.LruCache
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.foundation.BorderStroke
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import com.example.digitalselection.model.localTimestamp
import com.example.digitalselection.R
import com.example.digitalselection.ui.theme.WorkspaceAccent
import com.example.digitalselection.ui.theme.WorkspaceLead
import com.example.digitalselection.ui.theme.workspaceAccent
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.example.digitalselection.data.*
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.util.concurrent.TimeUnit

private val images = object : LruCache<String, Bitmap>(18 * 1024 * 1024) { override fun sizeOf(key: String, value: Bitmap) = value.allocationByteCount }
private val imageClient = OkHttpClient.Builder().followRedirects(false).callTimeout(7, TimeUnit.SECONDS).build()
private val validCatalogImage = Regex("https://img[0-9]{1,3}\\.360buyimg\\.com/[A-Za-z0-9_./-]{5,450}")

private suspend fun catalogImage(url: String): Bitmap? = withContext(Dispatchers.IO) {
    if (!validCatalogImage.matches(url)) return@withContext null
    images.get(url)?.let { return@withContext it }
    val detailed = url.replace("/n7/s80x80_jfs/", "/n1/s450x450_jfs/")
    fun fetch(target: String): Bitmap? = runCatching {
        imageClient.newCall(Request.Builder().url(target).build()).execute().use { response ->
            val body = response.body ?: return@use null
            if (!response.isSuccessful || body.contentType()?.type != "image" || body.source().request(1_048_577)) return@use null
            val data = body.source().readByteArray()
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeByteArray(data, 0, data.size, bounds)
            if (bounds.outWidth !in 1..1600 || bounds.outHeight !in 1..1600) return@use null
            BitmapFactory.decodeByteArray(data, 0, data.size)
        }
    }.getOrNull()
    (fetch(detailed) ?: url.takeIf { it != detailed }?.let(::fetch))?.also { images.put(url, it) }
}

internal class ShelfSession {
    var categories by mutableStateOf<List<ShelfCategory>>(emptyList())
    var nextPage by mutableStateOf<Int?>(null)
    var page by mutableIntStateOf(1)
    var token by mutableIntStateOf(0)
    var complete by mutableIntStateOf(-1)
}

@Composable
internal fun DigitalStorefront(
    controller: AnalysisCoordinator, session: ShelfSession, busy: Boolean, onProduct: (ShelfProduct) -> Unit,
    onVideos: () -> Unit, onJdCapture: () -> Unit, onBrowse: (String) -> Unit, modifier: Modifier = Modifier
) {
    var categoryId by rememberSaveable { mutableStateOf("all") }
    var showInsights by rememberSaveable { mutableStateOf(false) }
    var forceRefresh by remember { mutableStateOf(false) }
    val categories = session.categories
    var loading by remember { mutableStateOf(session.complete != session.token) }
    var failed by remember { mutableStateOf(false) }
    var query by rememberSaveable { mutableStateOf("") }
    var previewOpen by rememberSaveable { mutableStateOf(false) }
    val focus = LocalFocusManager.current

    LaunchedEffect(controller, session.page, session.token) {
        if (session.complete == session.token) return@LaunchedEffect
        loading = true
        failed = false
        try {
            val page = controller.loadStorefront(forceRefresh, session.page)
            session.categories = if (session.page == 1) page.categories else mergeShelf(session.categories, page.categories)
            session.nextPage = page.nextPage
            session.complete = session.token
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            failed = true
        } finally {
            loading = false
        }
    }

    val shown = categories.firstOrNull { it.id == categoryId }
    val all = categories.flatMap { it.products }.distinctBy { it.sku }
    val listing = shown?.products ?: categories.maxOfOrNull { it.products.size }?.let { longest ->
        (0 until longest).flatMap { index -> categories.mapNotNull { it.products.getOrNull(index) } }.distinctBy { it.sku }
    }.orEmpty()
    val hits = remember(listing, query) { searchShelf(listing, query) }
    fun select(item: ShelfProduct) {
        previewOpen = false
        focus.clearFocus()
        onProduct(item)
    }
    fun loadMore() {
        val page = session.nextPage ?: return
        forceRefresh = false
        session.page = page
        session.token++
    }
    LazyVerticalGrid(columns = GridCells.Fixed(2), modifier = modifier.testTag("live_catalog"),
        contentPadding = PaddingValues(16.dp), horizontalArrangement = Arrangement.spacedBy(9.dp),
        verticalArrangement = Arrangement.spacedBy(13.dp)) {
        item(span = { GridItemSpan(maxLineSpan) }) {
            Column(verticalArrangement = Arrangement.spacedBy(13.dp)) {
        val readAt = if (shown != null) shown.collectedAt else categories.mapNotNull { it.collectedAt }.minOrNull()
        CatalogSearchField(query,
            onChange = { query = it.take(65); previewOpen = true },
            onSubmit = { previewOpen = false; focus.clearFocus() },
            onClear = { query = ""; previewOpen = false })
        if (previewOpen && query.isNotBlank()) {
            Surface(Modifier.fillMaxWidth().testTag("catalog_search_preview"), shape = MaterialTheme.shapes.extraLarge,
                color = MaterialTheme.colorScheme.surface,
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)) {
                Column(Modifier.padding(horizontal = 10.dp, vertical = 7.dp)) {
                    if (hits.isEmpty()) Text("已加载榜单中暂无匹配", Modifier.padding(10.dp), style = MaterialTheme.typography.bodySmall)
                    hits.take(5).forEach { item ->
                        ShelfPreview(item, enabled = !busy) { select(item) }
                    }
                    if (hits.isNotEmpty()) TextButton(onClick = { previewOpen = false; focus.clearFocus() }) { Text("查看全部匹配") }
                    if (session.nextPage != null) TextButton(onClick = { loadMore() }, enabled = !loading) { Text("继续搜索更多榜单") }
                }
            }
        }
        CatalogHeader(readAt, all.size)
        val picks = workspaceAccent(WorkspaceAccent.Candidates)
        val insights = workspaceAccent(WorkspaceAccent.Compare)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilledTonalButton(onClick = onJdCapture, modifier = Modifier.weight(1f),
                colors = ButtonDefaults.filledTonalButtonColors(containerColor = picks.panel, contentColor = picks.ink)) {
                Text("浏览候选")
            }
            FilledTonalButton(onClick = { showInsights = true }, enabled = all.isNotEmpty(),
                colors = ButtonDefaults.filledTonalButtonColors(containerColor = insights.panel, contentColor = insights.ink),
                modifier = Modifier.weight(1f).testTag("open_catalog_insights")) {
                CatalogChartIcon()
                Spacer(Modifier.width(6.dp))
                Text("货架概览")
            }
        }
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(7.dp)) {
            FilterChip(selected = categoryId == "all", onClick = { categoryId = "all" }, label = { Text("全部") })
            categories.forEach { category ->
                FilterChip(selected = categoryId == category.id, onClick = { categoryId = category.id }, label = { Text(category.label) })
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(if (query.isBlank()) shown?.label ?: "榜单商品" else "匹配商品", Modifier.weight(1f),
                style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            TextButton(onClick = { onBrowse(shown?.id ?: "phone") }) { Text("京东目录") }
            TextButton(onClick = { forceRefresh = true; session.page = 1; session.token++ }, enabled = !loading,
                modifier = Modifier.testTag("refresh_catalog")) { Text("刷新") }
        }
        if (loading) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (!loading && failed) {
            Text("该页暂未读取，已加载商品仍可查看", style = MaterialTheme.typography.bodySmall)
            TextButton(onClick = { session.token++ }) { Text("重试这页") }
        } else if (!loading && hits.isEmpty() && !previewOpen) {
            Text("当前已加载榜单中暂无匹配", style = MaterialTheme.typography.bodySmall)
            shown?.let { cat -> TextButton(onClick = { onBrowse(cat.id) }) { Text("应用内查看京东目录") } }
        }
            }
        }
        if (!previewOpen || query.isBlank()) items(hits, key = { it.sku }) { item ->
            CatalogTile(item, !busy, Modifier.fillMaxWidth()) { select(item) }
        }
        item(span = { GridItemSpan(maxLineSpan) }) {
            Column {
                if (session.nextPage != null && (!previewOpen || query.isBlank())) {
                    FilledTonalButton(onClick = { loadMore() }, enabled = !loading,
                        modifier = Modifier.fillMaxWidth().testTag("catalog_next_page")) {
                        Text(if (loading) "正在读取…" else "加载下一页")
                    }
                }
                TextButton(onClick = onVideos) { Text("去测评发现") }
            }
        }
    }
    if (showInsights) StorefrontInsights(
        categories, categoryId, busy,
        close = { showInsights = false },
        showCategory = { category ->
            categoryId = category
            query = ""
            previewOpen = false
            focus.clearFocus()
            showInsights = false
        },
        openProduct = { item ->
            showInsights = false
            select(item)
        },
    )
}

@Composable
private fun CatalogHeader(readAt: String?, count: Int) {
    val theme = MaterialTheme.colorScheme
    Row(
        Modifier.fillMaxWidth().clip(MaterialTheme.shapes.extraLarge)
            .background(Brush.horizontalGradient(listOf(theme.primaryContainer, theme.surface, theme.tertiaryContainer))),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f).padding(horizontal = 16.dp, vertical = 13.dp),
            verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Text("京东公开榜单", color = theme.primary, style = MaterialTheme.typography.labelLarge)
            Text("挑选对比商品", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
            Text(readAt?.let { "已加载 $count 件 · ${localTimestamp(it)}" } ?: "正在读取公开商品",
                style = MaterialTheme.typography.labelSmall, color = theme.onSurfaceVariant)
        }
        Image(painterResource(R.drawable.workspace_editorial), contentDescription = null,
            modifier = Modifier.widthIn(max = 111.dp).height(104.dp).padding(end = 7.dp)
                .clip(MaterialTheme.shapes.large), contentScale = ContentScale.Crop)
    }
}

private fun mergeShelf(previous: List<ShelfCategory>, page: List<ShelfCategory>): List<ShelfCategory> {
    val ordered = previous.associateByTo(linkedMapOf()) { it.id }
    page.forEach { incoming ->
        val existing = ordered[incoming.id]
        if (existing == null) ordered[incoming.id] = incoming
        else if (incoming.products.isNotEmpty()) {
            val timestamps = listOfNotNull(existing.collectedAt, incoming.collectedAt)
            ordered[incoming.id] = existing.copy(products = (existing.products + incoming.products).distinctBy { it.sku },
                collectedAt = timestamps.minOrNull())
        }
    }
    return ordered.values.toList()
}

private val brandAliases = mapOf(
    "Apple" to "苹果 iPhone Mac MacBook iPad AirPods", "小米" to "xiaomi redmi 红米",
    "联想" to "lenovo thinkpad 小新 拯救者", "华为" to "huawei mate",
    "索尼" to "sony", "华硕" to "asus rog", "大疆" to "dji osmo", "三星" to "samsung galaxy"
)

private fun foldQuery(value: String) = java.text.Normalizer.normalize(value, java.text.Normalizer.Form.NFKC).lowercase()

internal fun searchShelf(items: List<ShelfProduct>, query: String): List<ShelfProduct> {
    val terms = foldQuery(query).trim().split(Regex("\\s+")).filter(String::isNotBlank)
    if (terms.isEmpty()) return items
    data class Match(val product: ShelfProduct, val score: Int)
    return items.mapNotNull { item ->
        val head = foldQuery(item.title)
        val index = foldQuery(listOfNotNull(item.title, item.brand, brandAliases[item.brand], item.sku).joinToString(" "))
        val scores = terms.map { term ->
            if (head.startsWith(term)) 8
            else if (head.contains(term)) 6
            else if (index.contains(term)) 4
            else if (term.length >= 3 && term.all { it in 'a'..'z' || it in '0'..'9' } &&
                index.split(Regex("[^a-z0-9]+")).any { token -> token.isNotEmpty() && isSubsequence(term, token) }) 1
            else 0
        }
        if (scores.contains(0)) null else Match(item, scores.sum())
    }.sortedByDescending { it.score }.map { it.product }
}

private fun isSubsequence(query: String, token: String): Boolean {
    var at = 0
    for (char in token) if (query[at] == char && ++at == query.length) return true
    return false
}

@Composable
internal fun ShelfPreview(item: ShelfProduct, enabled: Boolean, onOpen: () -> Unit) {
    val image by produceState<Bitmap?>(null, item.image) { value = item.image?.let { catalogImage(it) } }
    Surface(onClick = onOpen, enabled = enabled, color = MaterialTheme.colorScheme.surfaceContainerLow,
        shape = MaterialTheme.shapes.medium, modifier = Modifier.fillMaxWidth().testTag("preview_${item.sku}")) {
        Row(Modifier.padding(8.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Box(Modifier.size(44.dp).clip(RoundedCornerShape(8.dp)).background(MaterialTheme.colorScheme.surface),
                contentAlignment = Alignment.Center) {
                image?.let { Image(it.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Fit) }
            }
            Column(Modifier.weight(1f)) {
                Text(item.title, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge)
                item.brand?.let { Text(it, color = MaterialTheme.colorScheme.secondary, style = MaterialTheme.typography.labelSmall) }
            }
            Text("›", color = MaterialTheme.colorScheme.primary)
        }
    }
}

@Composable
private fun CatalogSearchField(value: String, onChange: (String) -> Unit, onSubmit: () -> Unit, onClear: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    val shape = MaterialTheme.shapes.extraLarge
    Surface(modifier = Modifier.fillMaxWidth(), shape = shape,
        color = colors.surface, border = BorderStroke(1.dp, colors.outlineVariant)) {
        TextField(value = value, onValueChange = onChange, singleLine = true, shape = shape,
            placeholder = { Text("搜索品牌、型号") },
            leadingIcon = {
                Canvas(Modifier.size(21.dp)) {
                    val stroke = 1.7.dp.toPx()
                    val lens = Offset(size.width * .43f, size.height * .43f)
                    drawCircle(colors.primary, size.minDimension * .27f, lens, style = Stroke(stroke))
                    drawLine(colors.primary, Offset(size.width * .62f, size.height * .62f),
                        Offset(size.width * .88f, size.height * .88f), stroke, StrokeCap.Round)
                }
            },
            trailingIcon = {
                if (value.isNotBlank()) IconButton(onClick = onClear,
                    modifier = Modifier.semantics { contentDescription = "清除搜索" }) {
                    Text("×", color = colors.primary, style = MaterialTheme.typography.titleLarge)
                }
            },
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
            keyboardActions = KeyboardActions(onSearch = { onSubmit() }),
            colors = TextFieldDefaults.colors(focusedContainerColor = colors.surface, unfocusedContainerColor = colors.surface,
                focusedTextColor = colors.onSurface, unfocusedTextColor = colors.onSurface,
                focusedIndicatorColor = Color.Transparent, unfocusedIndicatorColor = Color.Transparent),
            modifier = Modifier.fillMaxWidth().testTag("catalog_search"))
    }
}

@Composable
private fun CatalogChartIcon() {
    val color = LocalContentColor.current
    Canvas(Modifier.size(17.dp)) {
        val stroke = 1.8.dp.toPx()
        drawLine(color, Offset(size.width * .13f, size.height * .88f), Offset(size.width * .92f, size.height * .88f), stroke, StrokeCap.Round)
        listOf(.46f, .17f, .33f).forEachIndexed { index, top ->
            val x = size.width * (.27f + index * .25f)
            drawLine(color, Offset(x, size.height * top), Offset(x, size.height * .74f), stroke, StrokeCap.Round)
        }
    }
}

@Composable
private fun CatalogTile(item: ShelfProduct, enabled: Boolean, modifier: Modifier, open: () -> Unit) {
    val image by produceState<Bitmap?>(null, item.image) { value = item.image?.let { catalogImage(it) } }
    Card(onClick = open, enabled = enabled, modifier = modifier.testTag("catalog_item_${item.sku}"),
        shape = RoundedCornerShape(20.dp), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = .65f))) {
        Box(Modifier.fillMaxWidth().aspectRatio(1.11f).background(
            Brush.verticalGradient(listOf(MaterialTheme.colorScheme.surfaceContainerLow, MaterialTheme.colorScheme.surface))
        ), contentAlignment = Alignment.Center) {
            image?.let { Image(it.asImageBitmap(), null, Modifier.fillMaxSize().padding(11.dp), contentScale = ContentScale.Fit) }
        }
        Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 10.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            item.brand?.let { Text(it, color = MaterialTheme.colorScheme.secondary, style = MaterialTheme.typography.labelSmall) }
            Text(item.title, minLines = 2, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge)
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            Text("加入对比  +", Modifier.padding(top = 3.dp), color = MaterialTheme.colorScheme.primary,
                style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold)
        }
    }
}

internal fun PublicClip.toReviewClip() = ReviewClip(bvid, title, author, seconds, cover,
    parts.maxOfOrNull { it.page }?.coerceIn(1, 30) ?: 1, parts.map { PlaybackSegment(it.page, it.cid, it.durationSeconds) },
    baseline, publishedAt)

@Composable
internal fun PublicReviewShelf(controller: AnalysisCoordinator, keywords: List<String>, start: (ReviewClip, List<ReviewClip>) -> Unit) {
    val known = keywords.filter(String::isNotBlank).distinct()
    val categories = listOf("手机", "笔记本", "平板", "耳机", "数码相机")
    var productsScope by rememberSaveable(known) { mutableStateOf(known.isNotEmpty()) }
    val topics = if (productsScope && known.isNotEmpty()) known else categories
    var index by rememberSaveable(topics) { mutableIntStateOf(0) }
    var refresh by remember { mutableIntStateOf(0) }
    var rank by rememberSaveable(topics) { mutableStateOf(false) }
    var data by remember(controller, topics) { mutableStateOf<PublicVideoShelf?>(null) }
    var loading by remember { mutableStateOf(true) }
    var failed by remember { mutableStateOf(false) }
    val keyword = topics.getOrElse(index) { topics.first() }.take(65)
    val link = LocalUriHandler.current
    LaunchedEffect(controller, keyword, rank, refresh) {
        loading = true
        failed = false
        try { data = controller.publicVideoShelf(keyword, rank, refresh > 0) }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { failed = true }
        finally { loading = false }
    }
    val rows = data?.clips.orEmpty().map { it.toReviewClip() }
    Column(verticalArrangement = Arrangement.spacedBy(9.dp), modifier = Modifier.testTag("live_video_shelf")) {
        WorkspaceLead("测评发现", data?.collectedAt?.let { "搜索采集  ${localTimestamp(it)}" } ?: "B 站公开搜索")
        Row(verticalAlignment = Alignment.CenterVertically) {
            FilterChip(selected = rank, onClick = { rank = !rank }, enabled = !loading, label = { Text("AI 推荐") })
            TextButton(onClick = { refresh++ }, enabled = !loading) { Text("刷新") }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
            FilterChip(selected = !productsScope, onClick = { productsScope = false }, label = { Text("按品类") })
            FilterChip(selected = productsScope, onClick = { productsScope = true }, enabled = known.isNotEmpty(),
                label = { Text("本次商品") })
        }
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            topics.forEachIndexed { i, name ->
                FilterChip(selected = i == index, label = { Text(name, maxLines = 1) }, onClick = { data = null; index = i })
            }
        }
        if (loading) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (data?.rankMode == "llm") Text("首条由本地模型从来源列表中推荐", style = MaterialTheme.typography.labelMedium)
        else if (!loading && rank && rows.size > 1) Text("当前沿用来源顺序", style = MaterialTheme.typography.labelMedium)
        if (!loading && (failed || rows.isEmpty())) Text("本次未读到可用的视频条目", style = MaterialTheme.typography.bodySmall)
        rows.firstOrNull()?.let { featured ->
            val cover by produceState<Bitmap?>(null, featured.cover) { value = featured.cover?.let { catalogImage(it) } }
            Card(onClick = { start(featured, rows) }, modifier = Modifier.fillMaxWidth().testTag("featured_review"),
                shape = RoundedCornerShape(18.dp), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
                cover?.let { Image(it.asImageBitmap(), null, Modifier.fillMaxWidth().aspectRatio(16f / 9f), contentScale = ContentScale.Crop) }
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                    Text(featured.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold, maxLines = 2)
                    Text("播放测评 ›", color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelLarge)
                }
            }
            if (rows.size > 1) {
                Text("更多测评", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                ReviewGrid(rows.drop(1)) { start(it, rows) }
            }
        }
        data?.origin?.takeIf { it.startsWith("https://search.bilibili.com/all?") }?.let { url ->
            TextButton(onClick = { link.openUri(url) }) { Text("查看 B 站搜索原页") }
        }
    }
}
