package com.example.digitalselection.ui

import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.example.digitalselection.R

@Composable
internal fun DiscoveryBanner(onCompare: () -> Unit) {
    Card(
        modifier = Modifier.fillMaxWidth().testTag("discovery_banner"),
        shape = RoundedCornerShape(21.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer)
    ) {
        Image(
            painterResource(R.drawable.workspace_editorial),
            contentDescription = null,
            modifier = Modifier.fillMaxWidth().aspectRatio(2.15f),
            contentScale = ContentScale.Crop
        )
        Row(Modifier.fillMaxWidth().padding(start = 15.dp, end = 7.dp, top = 3.dp, bottom = 3.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Text("买前做个对比", Modifier.weight(1f), style = MaterialTheme.typography.titleMedium,
                color = MaterialTheme.colorScheme.onSecondaryContainer, fontWeight = FontWeight.SemiBold)
            TextButton(onClick = onCompare) { Text("选个型号 ›") }
        }
    }
}

@Composable
internal fun ReviewGrid(clips: List<ReviewClip>, onPlay: (ReviewClip) -> Unit) {
    val scale = LocalDensity.current.fontScale
    BoxWithConstraints(Modifier.fillMaxWidth()) {
        val columns = if (maxWidth.value >= shelfMinCardWidth(scale) * 2 + 10) 2 else 1
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            clips.chunked(columns).forEach { row ->
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    row.forEach { ReviewTile(it, Modifier.weight(1f), onPlay) }
                    if (columns == 2 && row.size == 1) Spacer(Modifier.weight(1f))
                }
            }
        }
    }
}

@Composable
internal fun RecentComparison(labels: List<String>, restored: Boolean, open: () -> Unit) {
    Surface(onClick = open, modifier = Modifier.fillMaxWidth().testTag("workspace_recent"),
        color = MaterialTheme.colorScheme.surface, shape = RoundedCornerShape(14.dp)) {
        Row(Modifier.padding(horizontal = 14.dp, vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(if (restored) "恢复上次对比" else "返回当前对比", fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.labelLarge,
                    modifier = if (restored) Modifier.testTag("restored_task_notice") else Modifier)
                Text("${labels.size} 个方案 · ${labels.joinToString(" / ")}", color = MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.labelMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
            }
            Text("›", color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.titleLarge)
        }
    }
}
