package com.example.digitalselection.ui

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.LruCache
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.util.Locale
import java.util.concurrent.TimeUnit

internal data class PlaybackSegment(val page: Int, val cid: Long?, val seconds: Int)

internal data class ReviewClip(
    val bvid: String,
    val title: String,
    val creator: String,
    val length: Int,
    val cover: String?,
    val parts: Int = 1,
    val segments: List<PlaybackSegment> = emptyList(),
    val verifiedLaptopBaseline: Boolean = false,
    val publishedAt: String? = null
)

// Selected public reviews with metadata verified against the project snapshots.
internal val FeaturedReviews = listOf(
    ReviewClip("BV1yXtjeSEDZ","没有AI，它有什么？iPhone 16 Pro国行评测！","影视飓风",1472,
        "https://i2.hdslb.com/bfs/archive/7479e0f479ed37fde449deff442aba2b6cb82af8.jpg",
        segments = listOf(PlaybackSegment(1, 25911951406L, 1472))),
    ReviewClip("BV1U3gb69EvL","iPhone 17 Pro · 续航实测全程","极客湾测试录像",26431,
        "https://i1.hdslb.com/bfs/archive/d31469556d87bb2d06ef57a7fabab49d767db0e1.jpg",
        segments = listOf(PlaybackSegment(1, 40208174271L, 26431)))
)

private val officialBvid = Regex("^BV[A-Za-z0-9]{10}$")
private val officialCover = Regex("^https://i[012]\\.hdslb\\.com/bfs/archive/[A-Za-z0-9_.@+-]{1,430}$")

internal fun playerUrl(bvid: String, part: Int, cid: Long? = null): String {
    require(officialBvid.matches(bvid) && part in 1..30)
    val selection = if (cid != null && cid > 0) "cid=$cid" else "p=$part"
    return "https://player.bilibili.com/player.html?bvid=$bvid&$selection&autoplay=1&danmaku=0&poster=0"
}

internal fun creatorAlternatePage(bvid: String): String? =
    if (bvid == "BV1yXtjeSEDZ") "https://m.youtube.com/watch?v=7VM7QPl9x6o" else null

internal fun isCreatorAlternatePage(value: String, bvid: String): Boolean {
    val alternate = creatorAlternatePage(bvid) ?: return false
    val expected = java.net.URI(alternate)
    val actual = runCatching { java.net.URI(value) }.getOrNull() ?: return false
    if (actual.scheme != "https" || actual.userInfo != null || actual.port !in listOf(-1, 443)) return false
    if (actual.host !in listOf("m.youtube.com", "www.youtube.com") || actual.path != "/watch") return false
    return actual.rawQuery.orEmpty().split('&').filter { it.substringBefore('=') == "v" }.singleOrNull() == expected.rawQuery
}

internal fun videoPageUrl(bvid: String, part: Int): String {
    require(officialBvid.matches(bvid) && part in 1..30)
    return "https://www.bilibili.com/video/$bvid/?p=$part"
}

internal fun isOfficialVideoPage(value: String, bvid: String, part: Int): Boolean {
    if (!officialBvid.matches(bvid) || part !in 1..30) return false
    val url = runCatching { java.net.URI(value) }.getOrNull() ?: return false
    if (url.scheme != "https" || url.userInfo != null || url.port !in listOf(-1, 443)) return false
    if (url.host !in listOf("www.bilibili.com", "m.bilibili.com")) return false
    if (url.path?.trimEnd('/') != "/video/$bvid") return false
    val selections = url.rawQuery.orEmpty().split('&').filter { it.substringBefore('=') == "p" }
    return if (selections.isEmpty()) part == 1 else selections.singleOrNull() == "p=$part"
}

internal fun looksLikeShortReplacement(expected: Int, observed: Double?): Boolean =
    expected >= 120 && observed != null && observed.isFinite() &&
        observed in 1.0..45.0 && observed < expected / 10.0

internal fun isOfficialPlayerPage(value: String): Boolean {
    val url = runCatching { java.net.URI(value) }.getOrNull() ?: return false
    if (url.scheme != "https" || url.userInfo != null || url.port !in listOf(-1,443)) return false
    return (url.host == "player.bilibili.com" && url.path == "/player.html") ||
        (url.host == "www.bilibili.com" && url.path == "/blackboard/webplayer/mbplayer.html")
}

private val coverClient by lazy {
    OkHttpClient.Builder().followRedirects(false).followSslRedirects(false)
        .callTimeout(8, TimeUnit.SECONDS).build()
}
private val coverCache by lazy {
    object : LruCache<String, Bitmap>(10 * 1024 * 1024) {
        override fun sizeOf(key: String, value: Bitmap): Int = value.allocationByteCount
    }
}

internal suspend fun loadCover(url: String): Bitmap? = withContext(Dispatchers.IO) {
    if (!officialCover.matches(url)) return@withContext null
    coverCache.get(url)?.let { return@withContext it }
    runCatching {
        coverClient.newCall(Request.Builder().url(url).build()).execute().use { response ->
            val body = response.body ?: return@use null
            if (!response.isSuccessful || body.contentType()?.type != "image" ||
                body.contentLength() > 2L * 1024 * 1024) return@use null
            val source = body.source()
            if (source.request(2L * 1024 * 1024 + 1)) return@use null
            val raw = source.readByteArray()
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeByteArray(raw, 0, raw.size, bounds)
            if (bounds.outWidth !in 1..4096 || bounds.outHeight !in 1..4096) return@use null
            val options = BitmapFactory.Options().apply { inSampleSize = if (bounds.outWidth > 1000) 2 else 1 }
            BitmapFactory.decodeByteArray(raw, 0, raw.size, options)?.also { coverCache.put(url, it) }
        }
    }.getOrNull()
}

internal fun clipDuration(seconds: Int): String = if (seconds >= 3600)
    String.format(Locale.ROOT, "%d:%02d:%02d", seconds / 3600, seconds / 60 % 60, seconds % 60)
else String.format(Locale.ROOT, "%d:%02d", seconds / 60, seconds % 60)

internal fun ReviewClip.publicationDate(): String? = publishedAt?.let { date ->
    runCatching { java.time.OffsetDateTime.parse(date).toLocalDate().toString() }.getOrNull()
}

internal fun ReviewClip.credit(): String = listOfNotNull(
    (if (verifiedLaptopBaseline) "笔吧评测室 · 基线来源" else creator).takeIf(String::isNotBlank),
    publicationDate()
).joinToString(" · ")

@Composable
internal fun ReviewTile(clip: ReviewClip, modifier: Modifier = Modifier, onPlay: (ReviewClip) -> Unit) {
    val poster by produceState<Bitmap?>(initialValue = null, clip.cover) {
        value = clip.cover?.let { loadCover(it) }
    }
    Card(
        onClick = { onPlay(clip) },
        modifier = modifier.testTag("video_record_${clip.bvid}"),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        shape = MaterialTheme.shapes.large
    ) {
        Box(Modifier.fillMaxWidth().aspectRatio(16f / 9).clip(RoundedCornerShape(topStart = 21.dp, topEnd = 21.dp))) {
            val tint = MaterialTheme.colorScheme.secondaryContainer
            val accent = MaterialTheme.colorScheme.primaryContainer
            Box(Modifier.fillMaxSize().background(Brush.linearGradient(listOf(tint, accent))))
            poster?.let { Image(it.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
            Box(Modifier.align(Alignment.Center).size(34.dp).background(Color.Black.copy(alpha = .55f), CircleShape),
                contentAlignment = Alignment.Center) {
                Canvas(Modifier.size(13.dp)) {
                    val triangle = Path().apply {
                        moveTo(size.width * .2f, 0f)
                        lineTo(size.width, size.height * .5f)
                        lineTo(size.width * .2f, size.height)
                        close()
                    }
                    drawPath(triangle, Color.White)
                }
            }
            if (clip.length > 0) Text(clipDuration(clip.length), color = Color.White,
                style = MaterialTheme.typography.labelSmall,
                modifier = Modifier.align(Alignment.BottomEnd).padding(7.dp)
                    .background(Color.Black.copy(alpha = .72f), RoundedCornerShape(5.dp)).padding(horizontal = 5.dp, vertical = 2.dp))
        }
        Column(Modifier.padding(horizontal = 10.dp, vertical = 9.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(clip.title, style = MaterialTheme.typography.titleSmall,
                maxLines = 2, minLines = 2, overflow = TextOverflow.Ellipsis)
            Text(if (clip.verifiedLaptopBaseline) "笔吧评测室 · 基线来源" else clip.creator,
                color = if (clip.verifiedLaptopBaseline) MaterialTheme.colorScheme.secondary else MaterialTheme.colorScheme.onSurfaceVariant,
                style = MaterialTheme.typography.labelSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
            clip.publicationDate()?.let { day ->
                Text(day, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.labelSmall)
            }
        }
    }
}

