package com.example.digitalselection.ui

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.material3.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import com.example.digitalselection.ui.theme.WorkspaceLead

internal fun LazyListScope.reviewItems(workspace: AnalysisWorkspace): Unit = with(workspace) {
    if (live) item(key = "public_videos") {
        val context = LocalContext.current
        val keywords = if (state.resultIsCurrent) result?.alternatives.orEmpty().map { it.label }
            else emptyList()
        // A retailer title from an in-flight import is not yet a verified analysis target.
        PublicReviewShelf(controller, keywords) { clip, related ->
            ReviewPlaybackActivity.launch(context, clip, darkTheme, related)
        }
    }
    if (live && result != null && state.resultIsCurrent) item(key = "related_reviews") {
        val context = LocalContext.current
        AnalysisSection("本次商品 · ${result.alternatives.size} 款") {
            Text(result.alternatives.joinToString(" · ") { it.label }, maxLines = 2, style = MaterialTheme.typography.bodyMedium)
        }
        Spacer(Modifier.height(12.dp))
        ReviewPanel(state, controller::reloadReports, chooseEvidence) { clip, queue -> ReviewPlaybackActivity.launch(context, clip, darkTheme, queue) }
    } else {
        item(key = "no_product_reviews") {
            AnalysisSection(if (state.busy) "正在更新测评" else "选择商品后查看相关实测") {
                if (state.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                else TextButton(onClick = { nav.page = WorkspacePage.Shop }) { Text("去京东选品") }
            }
        }
    }
    if (!live) item(key = "discovery_reviews") {
        val context = LocalContext.current
        Text("公开示例", style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(8.dp))
        ReviewGrid(FeaturedReviews) { ReviewPlaybackActivity.launch(context, it, darkTheme, FeaturedReviews) }
    }
}

internal fun LazyListScope.toolItems(
    workspace: AnalysisWorkspace,
    archive: AnalysisArchive,
    onThemeToggle: () -> Unit,
): Unit = with(workspace) {
    item(key = "tools_lead") {
        WorkspaceLead("资料与工具", if (state.connected) "资料服务已连接 · 管理来源与智能补查" else "资料服务待连接 · 可先使用离线档案")
    }
    item(key = "settings") {
        WorkspaceSettings(darkTheme, state.connected, onThemeToggle,
            onConnection = { dialogs.showConnection = true },
            onJdCapture = { nav.page = WorkspacePage.Picks },
            onOtherInputs = { draft.showManualImports = true; nav.page = WorkspacePage.Picks })
    }
    item(key = "offline_tool") {
        AnalysisSection("手机离线核查") {
            Text("检查存档中的配置、报价与测评方法。规则先查，手机模型可独立复核。", style = MaterialTheme.typography.bodySmall)
            OutlinedButton(onClick = { archive.open() }, modifier = Modifier.testTag("open_phone_offline")) {
                Text("打开离线档案")
            }
            if (archive.saved) Text("当前证据已保存到手机", style = MaterialTheme.typography.labelSmall, modifier = Modifier.testTag("offline_saved_notice"))
        }
    }
    if (live && result != null && !nav.showAgent) item(key = "agent_shortcut") {
        AnalysisSection("智能补查") {
            OutlinedButton(onClick = { nav.showAgent = true }, modifier = Modifier.testTag("open_agent_workspace")) {
                Text("补查当前对比")
            }
        }
    }
    if (live && result != null && nav.showAgent) item(key = "agent_tool") {
        AgentPanel(controller.agent, result, state.resultIsCurrent && !state.busy,
            { nav.page = WorkspacePage.Compare; controller.resume() },
            images.openPicker,
            { dialogs.showAgentLink = true })
    } else if (!live || result == null) item {
        AnalysisSection("智能补查") {
            Text("完成一次真实商品分析后，可按证据缺口补查。", style = MaterialTheme.typography.bodySmall)
            TextButton(onClick = { nav.page = WorkspacePage.Shop }) { Text("去选购") }
        }
    }
}
