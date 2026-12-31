package com.example.digitalselection.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.ui.Alignment
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.AnalysisResult
import com.example.digitalselection.ui.theme.WorkspaceAccent
import com.example.digitalselection.ui.theme.workspaceAccent

internal enum class WorkspacePage(val label: String, val key: String, val accent: WorkspaceAccent) {
    Shop("货架", "shop", WorkspaceAccent.Catalog),
    Picks("候选", "picks", WorkspaceAccent.Candidates),
    Compare("对比", "compare", WorkspaceAccent.Compare),
    Reviews("测评", "reviews", WorkspaceAccent.Reviews),
    Tools("工作台", "tools", WorkspaceAccent.Tools)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun WorkspaceAppBar(page: WorkspacePage, onSettings: () -> Unit) {
    val accent = workspaceAccent(page.accent)
    TopAppBar(
        title = {
            Text(
                when (page) {
                    WorkspacePage.Shop -> "数码选购"
                    WorkspacePage.Picks -> "浏览候选"
                    WorkspacePage.Compare -> "商品对比"
                    WorkspacePage.Reviews -> "数码测评"
                    WorkspacePage.Tools -> "工作台"
                },
                style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        },
        actions = {
            FilledTonalIconButton(onClick = onSettings, modifier = Modifier.testTag("workspace_settings").semantics { contentDescription = "打开工作台设置" },
                colors = IconButtonDefaults.filledTonalIconButtonColors(containerColor = accent.panel, contentColor = accent.ink)) {
                SettingsMark()
            }
        },
        colors = TopAppBarDefaults.topAppBarColors(containerColor = MaterialTheme.colorScheme.background)
    )
}

@Composable
internal fun WorkspaceNavBar(page: WorkspacePage, onChange: (WorkspacePage) -> Unit) {
    val colors = MaterialTheme.colorScheme
    Surface(color = colors.surface) {
        Column(Modifier.navigationBarsPadding()) {
            HorizontalDivider(color = colors.outlineVariant)
            Row(Modifier.fillMaxWidth().selectableGroup().padding(horizontal = 6.dp, vertical = 6.dp),
                horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                WorkspacePage.entries.forEach { target ->
                    val selected = page == target
                    val accent = workspaceAccent(target.accent)
                    Column(Modifier.weight(1f).heightIn(min = 56.dp).clip(RoundedCornerShape(12.dp))
                        .background(if (selected) accent.panel else colors.surface)
                        .selectable(selected, role = Role.Tab) { onChange(target) }
                        .padding(vertical = 8.dp).testTag("workspace_${target.key}"),
                        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        CompositionLocalProvider(LocalContentColor provides if (selected) accent.ink else colors.onSurfaceVariant) {
                            WorkspaceIcon(target)
                            Text(target.label, maxLines = 2, textAlign = TextAlign.Center, style = MaterialTheme.typography.labelMedium,
                                fontWeight = if (selected) FontWeight.Bold else FontWeight.Medium)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun SettingsMark() {
    val color = LocalContentColor.current
    Canvas(Modifier.size(21.dp)) {
        val radius = size.minDimension * .33f
        val stroke = 1.65.dp.toPx()
        drawCircle(color, radius, center, style = Stroke(stroke))
        drawCircle(color, radius * .33f, center, style = Stroke(stroke))
        repeat(8) { index ->
            val angle = index * PI / 4
            val direction = Offset(cos(angle).toFloat(), sin(angle).toFloat())
            drawLine(color, center + direction * radius, center + direction * (radius * 1.25f), stroke, StrokeCap.Round)
        }
    }
}

@Composable
private fun WorkspaceIcon(page: WorkspacePage) {
    val color = LocalContentColor.current
    Canvas(Modifier.size(22.dp)) {
        val factor = size.width / 24
        val stroke = Stroke(width = 1.8f * factor)
        fun point(x: Float, y: Float) = Offset(x * factor, y * factor)
        when (page) {
            WorkspacePage.Shop -> {
                drawRoundRect(color, point(4f, 8f), Size(16 * factor, 13 * factor), CornerRadius(2 * factor), style = stroke)
                drawArc(color, 180f, 180f, false, point(8f, 3f), Size(8 * factor, 10 * factor), style = stroke)
            }
            WorkspacePage.Picks -> {
                drawRoundRect(color, point(5f, 4f), Size(14 * factor, 16 * factor), CornerRadius(3 * factor), style = stroke)
                drawLine(color, point(8f, 9f), point(16f, 9f), stroke.width)
                drawLine(color, point(8f, 14f), point(14f, 14f), stroke.width)
            }
            WorkspacePage.Compare -> {
                drawRoundRect(color, point(4f, 4f), Size(16 * factor, 16 * factor), CornerRadius(2 * factor), style = stroke)
                drawLine(color, point(8f, 15f), point(8f, 11f), stroke.width)
                drawLine(color, point(12f, 15f), point(12f, 8f), stroke.width)
                drawLine(color, point(16f, 15f), point(16f, 10f), stroke.width)
            }
            WorkspacePage.Reviews -> {
                drawRoundRect(color, point(3f, 5f), Size(18 * factor, 14 * factor), CornerRadius(2 * factor), style = stroke)
                drawPath(Path().apply { moveTo(10 * factor, 9 * factor); lineTo(15 * factor, 12 * factor); lineTo(10 * factor, 15 * factor); close() }, color)
            }
            WorkspacePage.Tools -> {
                val outline = Path().apply {
                    moveTo(12 * factor, 2 * factor)
                    lineTo(21 * factor, 6 * factor)
                    lineTo(21 * factor, 13 * factor)
                    quadraticTo(20 * factor, 19 * factor, 12 * factor, 22 * factor)
                    quadraticTo(4 * factor, 19 * factor, 3 * factor, 13 * factor)
                    lineTo(3 * factor, 6 * factor)
                    close()
                }
                drawPath(outline, color, style = stroke)
                drawLine(color, point(8f, 12f), point(11f, 15f), stroke.width)
                drawLine(color, point(11f, 15f), point(17f, 9f), stroke.width)
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun WorkspaceResultTabs(live: Boolean, selected: Int, onSelect: (Int) -> Unit) {
    val accent = workspaceAccent(WorkspaceAccent.Compare)
    val tabs = resultTabsFor(live)
    val current = normalizedResultTab(live,selected,true)
    val currentIndex = tabs.indexOfFirst { it.first == current }
    val drawTabs: @Composable () -> Unit = {
        tabs.forEach { (id, title) ->
            Tab(current == id, onClick = { onSelect(id) }, modifier = Modifier.testTag("result_tab_$id"),
                selectedContentColor = accent.ink, unselectedContentColor = MaterialTheme.colorScheme.onSurfaceVariant,
                text = { Text(title, maxLines = 2, textAlign = TextAlign.Center) })
        }
    }
    val scale = LocalDensity.current.fontScale
    BoxWithConstraints(Modifier.fillMaxWidth().testTag("workspace_result_tabs")) {
        if (useScrollingResultTabs(maxWidth.value,scale)) {
            PrimaryScrollableTabRow(selectedTabIndex=currentIndex,containerColor=MaterialTheme.colorScheme.surface,
                edgePadding=4.dp,tabs=drawTabs)
        } else {
            PrimaryTabRow(selectedTabIndex=currentIndex,containerColor=MaterialTheme.colorScheme.surface,tabs=drawTabs)
        }
    }
}

@Composable
internal fun ResultOverview(state: AnalysisState, live: Boolean, onSelect: (Int) -> Unit) {
    val result = state.result ?: return
    val report = state.audit
    val gapCount = report?.counts?.get("missing")
    val conflictCount = report?.counts?.get("conflict")
    val accent = workspaceAccent(WorkspaceAccent.Compare)
    Surface(
        modifier = Modifier.fillMaxWidth().testTag("workspace_overview"),
        shape = RoundedCornerShape(24.dp),
        color = accent.panel,
        contentColor = MaterialTheme.colorScheme.onSurface
    ) {
        Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
            Text(
                if (result.alternatives.size == 1) "单品分析" else "比较 ${result.alternatives.size} 个方案",
                modifier = Modifier.testTag("analysis_result").semantics { contentDescription = "result:${result.id}" },
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.SemiBold
            )
            if (!state.resultIsCurrent) {
                Text("上次结果 · 当前资料尚未核验完成", color = MaterialTheme.colorScheme.error,
                    style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.testTag("overview_previous_result"))
            }
            result.alternatives.forEach { alternative ->
                Text(alternative.label, style = MaterialTheme.typography.titleMedium, maxLines = 3, overflow = TextOverflow.Ellipsis)
            }
            if (state.resultIsCurrent) {
                Text(
                    when {
                        result.mode == "mock" -> "模拟数据"
                        result.partial -> "资料有缺口 · 已保留可核验证据"
                        else -> "已返回分析结果"
                    },
                    style = MaterialTheme.typography.bodySmall
                )
            }
        }
    }
    if (live && state.resultIsCurrent) {
        Spacer(Modifier.height(12.dp))
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            val quoteCount = (state.prices?.quotes?.size ?: 0) + state.observedJdPrices.size
            val priceDetail = if (quoteCount > 0) "$quoteCount 条报价" else
                overviewValue(state.prices?.quotes?.size,state.pricesLoading,state.pricesError,"条报价")
            val reviewDetail = overviewValue(state.reviews?.measurements?.size,state.reviewsLoading,state.reviewsError,"条实测")
            val scale = LocalDensity.current.fontScale
            BoxWithConstraints(Modifier.fillMaxWidth()) {
                if (useScrollingResultTabs(maxWidth.value,scale)) {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        OverviewLink("价格",priceDetail,Modifier.fillMaxWidth(),"overview_prices",WorkspaceAccent.Candidates) { onSelect(3) }
                        OverviewLink("测评",reviewDetail,Modifier.fillMaxWidth(),"overview_reviews",WorkspaceAccent.Reviews) { onSelect(4) }
                    }
                } else {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OverviewLink("价格",priceDetail,Modifier.weight(1f),"overview_prices",WorkspaceAccent.Candidates) { onSelect(3) }
                        OverviewLink("测评",reviewDetail,Modifier.weight(1f),"overview_reviews",WorkspaceAccent.Reviews) { onSelect(4) }
                    }
                }
            }
            OverviewLink(
                "证据核对",
                when {
                    state.auditLoading -> "正在读取"
                    state.auditError != null -> "暂不可用 · 可重试"
                    report == null -> "等待核对记录"
                    else -> "${gapCount ?: 0} 组缺口 · ${conflictCount ?: 0} 组冲突"
                },
                Modifier.fillMaxWidth(), "overview_audit", WorkspaceAccent.Tools
            ) { onSelect(1) }
        }
    }
}

private fun overviewValue(count: Int?, loading: Boolean, error: String?, unit: String): String = when {
    loading -> "正在读取"
    error != null -> "暂不可用"
    count == null -> "等待资料"
    count == 0 -> "尚无可核验资料"
    else -> "$count $unit"
}

@Composable
private fun OverviewLink(title: String, detail: String, modifier: Modifier, tag: String, accent: WorkspaceAccent, open: () -> Unit) {
    val tint = workspaceAccent(accent)
    Card(onClick = open, modifier = modifier.testTag(tag), colors = CardDefaults.cardColors(containerColor = tint.panel)) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold, color = tint.ink)
            Text(detail, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}
