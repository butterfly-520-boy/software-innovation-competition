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
import androidx.compose.ui.platform.LocalDensity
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
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.isActive
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.util.concurrent.TimeUnit

private val images = object : LruCache<String, Bitmap>(18 * 1024 * 1024) { override fun sizeOf(key: String, value: Bitmap) = value.allocationByteCount }
private val imageClient = OkHttpClient.Builder().followRedirects(false).callTimeout(7, TimeUnit.SECONDS).build()


private suspend fun catalogImage(url: String): Bitmap? = withContext(Dispatchers.IO) {
    if (!isOfficialShelfImage(url)) return@withContext null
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
    var state by mutableStateOf(ShelfLoadState())
        private set
    fun refresh() { state = state.refresh() }
    fun more() { state = state.more() }
    fun retry() { state = state.retryFailed() }
    fun accept(request: ShelfRequest, page: ShelfPage) { state = state.accept(request, page) }
    fun fail(request: ShelfRequest) { state = state.fail(request) }
    fun cancel(request: ShelfRequest) { state = state.cancel(request) }
}

@Composable
internal fun DigitalStorefront(
    controller: AnalysisCoordinator, session: ShelfSession, busy: Boolean, onProduct: (ShelfProduct) -> Unit,
    onVideos: () -> Unit, onJdCapture: () -> Unit, onBrowse: (String) -> Unit, modifier: Modifier = Modifier
) {
    var categoryId by rememberSaveable { mutableStateOf("all") }
    var showInsights by rememberSaveable { mutableStateOf(false) }
    val load = session.state
    val categories = load.categories
    val loading = load.loading
    val failed = load.failed
    var query by rememberSaveable { mutableStateOf("") }
    var previewOpen by rememberSaveable { mutableStateOf(false) }
    val focus = LocalFocusManager.current

    LaunchedEffect(controller, load.pending) {
        val request = load.pending ?: return@LaunchedEffect
        try {
            val response = controller.loadStorefront(request.refresh, request.page)
            currentCoroutineContext().ensureActive()
            session.accept(request, response)
        } catch (cancelled: CancellationException) {
            session.cancel(request)
            throw cancelled
        } catch (_: Exception) {
            session.fail(request)
        }
    }
    LaunchedEffect(categories, categoryId) {
        if (categories.isNotEmpty() && categoryId != "all" && categories.none { it.id == categoryId }) categoryId = "all"
    }

    val shown = categories.firstOrNull { it.id == categoryId }
    val all = remember(categories) { categories.flatMap { it.products }.distinctBy { it.sku } }
    val listing = remember(categories, categoryId) { shelfListing(categories, categoryId) }
    val index = remember(listing) { ShelfSearchIndex(listing) }
    val hits = remember(index, query) { index.search(query) }
    fun select(item: ShelfProduct) {
        previewOpen = false
        focus.clearFocus()
        onProduct(item)
    }
    fun loadMore() = session.more()
    val minCard = shelfMinCardWidth(LocalDensity.current.fontScale).dp
    LazyVerticalGrid(columns = GridCells.Adaptive(minSize = minCard), modifier = modifier.testTag("live_catalog"),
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
                    if (hits.isEmpty()) Text(if (loading) "正在读取榜单" else "已加载榜单中暂无匹配", Modifier.padding(10.dp), style = MaterialTheme.typography.bodySmall)
                    hits.take(5).forEach { item ->
                        ShelfPreview(item, enabled = !busy) { select(item) }
                    }
                    if (hits.isNotEmpty()) TextButton(onClick = { previewOpen = false; focus.clearFocus() }) { Text("查看全部匹配") }
                    if (load.canLoadMore) TextButton(onClick = { loadMore() }) { Text("继续搜索更多榜单") }
                }
            }
        }
        CatalogHeader(readAt, all.size, loading, failed, load.stale)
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
            TextButton(onClick = session::refresh, enabled = !loading,
                modifier = Modifier.testTag("refresh_catalog")) { Text("刷新") }
        }
        if (loading) {
            LinearProgressIndicator(Modifier.fillMaxWidth())
            Text(if (load.stale) "刷新中 · 暂时保留上次榜单" else "读取第 ${load.pending?.page ?: 1} 页", style = MaterialTheme.typography.labelSmall)
        }
        if (!loading && failed) {
            Text(if (load.stale) "刷新失败 · 下列为上次读取的榜单" else "该页暂未读取，已加载商品仍可查看", style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.error)
            TextButton(onClick = session::retry, modifier = Modifier.testTag("catalog_retry_page")) { Text("重试这页") }
        } else if (!loading && hits.isEmpty() && !previewOpen) {
            Text(shelfEmptyMessage(query,shown!=null), style = MaterialTheme.typography.bodySmall,
                modifier = Modifier.testTag("catalog_empty_notice"))
            if (query.isBlank()) TextButton(onClick = onJdCapture, modifier = Modifier.testTag("catalog_empty_import")) {
                Text("去候选页导入链接或截图")
            }
            shown?.let { cat -> TextButton(onClick = { onBrowse(cat.id) }) { Text("应用内查看京东目录") } }
        }
        when (load.notice) {
            ShelfNotice.DuplicatePage -> Text("下一页未带来新商品，已停止重复加载；可刷新榜单。", style = MaterialTheme.typography.labelSmall)
            ShelfNotice.InvalidNextPage -> Text("下一页信息异常，已停止翻页；现有商品仍可使用。", style = MaterialTheme.typography.labelSmall)
            ShelfNotice.None -> Unit
        }
            }
        }
        if (!previewOpen || query.isBlank()) items(hits, key = { it.sku }) { item ->
            CatalogTile(item, !busy, Modifier.fillMaxWidth()) { select(item) }
        }
        item(span = { GridItemSpan(maxLineSpan) }) {
            Column {
                if (load.canLoadMore && (!previewOpen || query.isBlank())) {
                    FilledTonalButton(onClick = { loadMore() },
                        modifier = Modifier.fillMaxWidth().testTag("catalog_next_page")) {
                        Text("加载下一页")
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
private fun CatalogHeader(readAt: String?, count: Int, loading: Boolean, failed: Boolean, stale: Boolean) {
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
            Text(readAt?.let { "${if (stale) "上次榜单" else "已加载"} $count 件 · ${localTimestamp(it)}" }
                ?: when { loading -> "正在读取公开商品"; failed -> "未取得公开榜单"; else -> "本次尚无可用商品" },
                style = MaterialTheme.typography.labelSmall, color = theme.onSurfaceVariant)
        }
        Image(painterResource(R.drawable.workspace_editorial), contentDescription = null,
            modifier = Modifier.widthIn(max = 111.dp).height(104.dp).padding(end = 7.dp)
                .clip(MaterialTheme.shapes.large), contentScale = ContentScale.Crop)
    }
}

@Composable
internal fun ShelfPreview(item: ShelfProduct, enabled: Boolean, onOpen: () -> Unit) {
    val image by produceState<Bitmap?>(null, item.image) {
        value = null
        value = item.image?.let { catalogImage(it) }
    }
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
    val image by produceState<Bitmap?>(null, item.image) {
        value = null
        value = item.image?.let { catalogImage(it) }
    }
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
            Text(item.title, minLines = 2, maxLines = if (LocalDensity.current.fontScale > 1.25f) 4 else 3,
                overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge)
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
    val categories = reviewDiscoveryCategories
    var productsScope by rememberSaveable(known) { mutableStateOf(known.isNotEmpty()) }
    val topics = if (productsScope && known.isNotEmpty()) known else categories
    var index by rememberSaveable(topics) { mutableIntStateOf(0) }
    var rank by rememberSaveable(topics) { mutableStateOf(false) }
    val keyword = topics.getOrElse(index) { topics.first() }.take(65)
    var refresh by remember(controller, keyword, rank) { mutableIntStateOf(0) }
    var data by remember(controller, keyword, rank) { mutableStateOf<PublicVideoShelf?>(null) }
    var loading by remember(controller, keyword, rank) { mutableStateOf(true) }
    var failed by remember(controller, keyword, rank) { mutableStateOf(false) }
    val link = LocalUriHandler.current
    LaunchedEffect(controller, keyword, rank, refresh) {
        loading = true
        failed = false
        try {
            val result = controller.publicVideoShelf(keyword, rank, refresh > 0)
            currentCoroutineContext().ensureActive()
            if (result.status != "ready") {
                failed = true
                if (data == null) data = result
            } else data = result
        }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { failed = true }
        finally { if (currentCoroutineContext().isActive) loading = false }
    }
    val rows = remember(data) { data?.clips.orEmpty().map { it.toReviewClip() } }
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
                FilterChip(selected = i == index, label = { Text(name, maxLines = 1) }, onClick = { if (index != i) index = i })
            }
        }
        if (loading) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (loading && rows.isNotEmpty()) Text("正在刷新 · 暂显示同一搜索的旧记录", style = MaterialTheme.typography.labelSmall)
        if (failed && rows.isNotEmpty()) Text("刷新失败 · 下列为上次读取的同一搜索结果", style = MaterialTheme.typography.labelSmall)
        if (!loading && !failed && data?.rankMode == "llm") Text("首条由本地模型从来源列表中推荐", style = MaterialTheme.typography.labelMedium)
        else if (!loading && !failed && rank && rows.size > 1) Text("当前沿用来源顺序", style = MaterialTheme.typography.labelMedium)
        if (!loading && rows.isEmpty()) Text(if (failed) "本次未读到可用的视频条目，可刷新重试" else "这一搜索没有可用测评条目", style = MaterialTheme.typography.bodySmall)
        rows.firstOrNull()?.let { featured ->
            // Reuse the official Bilibili-only cover loader, never the JD catalog host policy.
            val cover by produceState<Bitmap?>(null, featured.cover) {
                value = null
                value = featured.cover?.let { loadCover(it) }
            }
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
