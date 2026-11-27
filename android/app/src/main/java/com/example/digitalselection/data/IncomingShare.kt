package com.example.digitalselection.data

import java.net.URI

/** Passive ACTION_SEND intake only. No clipboard polling or background screen access. */
data class IncomingShare(val title: String, val url: String?, val origin: String = "share") {
    val query: String get() = title.ifBlank { "请识别分享的产品" }
    companion object {
        fun parse(text: String, subject: String? = null, origin: String = "share"): IncomingShare? {
            val bounded = text.take(20_000).trim()
            val subjectText = subject.orEmpty().take(300).trim()
            if (bounded.isBlank() && subjectText.isBlank()) return null
            val candidate = Regex("https?://[^\\s<>\"，。；、【】]+", RegexOption.IGNORE_CASE)
                .find(bounded)?.value?.trimEnd('.', ',', ';', '!', '?', ')', ']', '}', '）', '！', '？', '》')
            val url = candidate?.takeIf { raw -> raw.length <= 2048 && runCatching {
                val uri = URI(raw)
                uri.scheme.lowercase() in listOf("http", "https") && !uri.host.isNullOrBlank() && uri.userInfo == null
            }.getOrDefault(false) }
            val description = bounded.replace(Regex("https?://\\S+", RegexOption.IGNORE_CASE), " ")
                .replace(Regex("\\s+"), " ").trim()
            return IncomingShare(listOf(subjectText, description).filter { it.isNotBlank() }.distinct().joinToString(" · ").take(300), url, origin)
        }
    }
}
