package com.example.digitalselection.ui

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.*
import com.example.digitalselection.shopping.canCheckJdPhone
import com.example.digitalselection.shopping.memorySpec
import java.time.Instant
import kotlinx.coroutines.delay

/** Gather only matched observations. This reads the in-app session, never clipboard or screen contents. */
internal fun AnalysisResult.agentQuoteOptions(
    observations: Map<String, JdObservedPrice>, now: Instant
): List<AgentQuote> {
    if (mode != "live") return emptyList()
    return alternatives.mapNotNull { item ->
        val ledger = observations[item.id] ?: return@mapNotNull null
        if (item.productId.isBlank() || !ledger.recent(now) || !canCheckJdPhone(item.label) ||
            !acceptsObservation(item, ledger.title)) return@mapNotNull null
        val spec = memorySpec(ledger.title)
        val disk = spec.storage ?: return@mapNotNull null
        runCatching {
            AgentQuote(item.id, item.productId, item.variantId, ledger.amount.toPlainString(),
                ledger.label, ledger.observedAt, disk, spec.ram)
        }.getOrNull()
    }
}

internal data class QuotePrompt(val goal: String, val choices: List<AgentQuote>, val previousJobId:String? = null)

@Composable
internal fun AgentQuoteDialog(
    prompt: QuotePrompt, result: AnalysisResult,
    onClose: () -> Unit, onSubmit: (List<AgentQuote>) -> Unit
) {
    // Consent deliberately expires on any state loss, including rotation or a new submission.
    var selected by remember(prompt) { mutableStateOf(emptySet<AgentQuote>()) }
    var now by remember(prompt) { mutableStateOf(Instant.now()) }
    LaunchedEffect(prompt) {
        while (true) {
            delay(1_000)
            now = Instant.now()
            // Once a selection expires, a later clock adjustment must not silently restore consent.
            selected = selected.filter { freshQuoteAt(it.observedAt, now) }.toSet()
        }
    }
    val fresh = selected.filter { freshQuoteAt(it.observedAt, now) }
    val colors = MaterialTheme.colorScheme
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text("本次核查要使用哪些京东价？", style = MaterialTheme.typography.titleLarge) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("仅勾选的金额、价类、时间、配置与商品标识会发给当前后端，随本次任务保存。不会发送页面标题、截图或账号，报价原文不交给大模型。")
                prompt.choices.forEach { quote ->
                    val checked = quote in fresh
                    val available = freshQuoteAt(quote.observedAt, now)
                    Surface(shape = RoundedCornerShape(12.dp),
                        color = if (checked) colors.primaryContainer else colors.surfaceContainerHighest) {
                        Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag("confirm_quote_${quote.alternativeId}")
                            .toggleable(checked, enabled = available, role = Role.Checkbox) {
                                selected = if (it) selected + quote else selected - quote
                            }.padding(10.dp), verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                                Text(result.label(quote.alternativeId), fontWeight = FontWeight.SemiBold)
                                Text("¥${quote.amount} · ${quote.kind}", style = MaterialTheme.typography.titleMedium)
                                Text("${quote.configuration} · ${localTimestamp(quote.observedAt)}", style = MaterialTheme.typography.bodySmall)
                                if (!available) Text("已超过核价时限", color = colors.error)
                            }
                            Checkbox(checked, onCheckedChange = null, enabled = available)
                        }
                    }
                }
                Text("请核对配置和优惠资格。跳过时仍可用公开证据选购。", style = MaterialTheme.typography.bodySmall)
            }
        },
        confirmButton = {
            Button({
                val selectedNow = selected.filter { freshQuoteAt(it.observedAt, Instant.now()) }
                if (selectedNow.isNotEmpty()) onSubmit(selectedNow) else selected = emptySet()
            }, enabled = fresh.isNotEmpty(),
                modifier = Modifier.testTag("send_selected_quotes")) { Text("确认使用 ${fresh.size} 条") }
        },
        dismissButton = {
            TextButton({ onSubmit(emptyList()) }, modifier = Modifier.testTag("skip_jd_quotes")) { Text("跳过并分析") }
        }
    )
}

@Composable
internal fun AgentQuoteResult(review: AgentQuoteReview, onPrice: () -> Unit) {
    val q = review.quote
    var expired by remember(q.observedAt) { mutableStateOf(!freshQuoteAt(q.observedAt, Instant.now())) }
    LaunchedEffect(q.observedAt) {
        while (!expired) {
            delay(1_000)
            expired = !freshQuoteAt(q.observedAt, Instant.now())
        }
    }
    val caption = when {
        expired && review.status == "usable" -> "本轮曾采用 · 当前已过期"
        expired -> "当前已过期"
        review.status == "usable" -> "本轮可用标价"
        review.status == "conditional" -> "附带条件"
        review.status == "expired" -> "已过期"
        else -> "待核实"
    }
    val colors = MaterialTheme.colorScheme
    Surface(onClick = onPrice, color = if (review.status == "usable" && !expired) colors.secondaryContainer else colors.tertiaryContainer,
        shape = RoundedCornerShape(10.dp), modifier = Modifier.fillMaxWidth().testTag("agent_quote_${q.alternativeId}")
            .semantics { stateDescription = caption }) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("京东 · 用户确认 · $caption  ›", style = MaterialTheme.typography.labelMedium)
            Text("¥${q.amount} · ${q.kind}", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            Text("${q.configuration} · ${localTimestamp(q.observedAt)}", style = MaterialTheme.typography.bodySmall)
            Text(review.note, style = MaterialTheme.typography.bodySmall)
            if (expired) Text("这是本轮历史读数，不是当前可使用的价格；重新比较须重新核价。",
                style = MaterialTheme.typography.bodySmall, color = colors.onTertiaryContainer)
        }
    }
}
