package com.example.digitalselection.data

import com.google.gson.JsonParser
import kotlinx.coroutines.delay
import kotlinx.coroutines.suspendCancellableCoroutine
import java.io.IOException
import java.net.Proxy
import java.net.URI
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody

internal fun needsFreshLoopbackRead(method: String, host: String, error: IOException): Boolean =
    method == "GET" && host in setOf("127.0.0.1", "localhost", "::1") && error !is ApiException

/** One connection and session policy for every endpoint. No task or UI state lives here. */
internal class ShoppingTransport(baseUrl: String, private val sessionId: String, private val live: Boolean) {
    private val base = baseUrl.trim().trimEnd('/').also {
        val uri = URI(it)
        require(uri.scheme in listOf("http", "https") && uri.host != null && uri.userInfo == null &&
            uri.query == null && uri.fragment == null) { "请输入服务根地址，例如 http://127.0.0.1:8765" }
    }
    private val client = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(12, TimeUnit.SECONDS)
        .callTimeout(20, TimeUnit.SECONDS)
        .retryOnConnectionFailure(false)
        .apply {
            if (URI(base).host in listOf("127.0.0.1", "localhost", "10.0.2.2", "::1")) proxy(Proxy.NO_PROXY)
        }.build()

    private val slowClient by lazy {
        client.newBuilder().callTimeout(78, TimeUnit.SECONDS).readTimeout(75, TimeUnit.SECONDS).build()
    }
    private val screenshotClient by lazy {
        client.newBuilder().callTimeout(100, TimeUnit.SECONDS).readTimeout(90, TimeUnit.SECONDS).build()
    }

    suspend fun request(
        method: String, path: String, body: String? = null, key: String? = null,
        revision: Int? = null, scenario: String? = null,
    ): String {
        val url = base + if (live) path.replaceFirst("/v1/", "/v1/live/") else path
        val request = Request.Builder()
            .url(url)
            .header("Accept", "application/json")
            .header(if (live) "X-Client-Session" else "X-Mock-Session", sessionId)
            .apply {
                key?.let { header("Idempotency-Key", it) }
                revision?.let { header("If-Task-Revision", it.toString()) }
                if (!live) scenario?.let { header("X-Mock-Scenario", it) }
            }
            .method(method, body?.toRequestBody("application/json; charset=utf-8".toMediaType()))
            .build()
        val slow = path.startsWith("/v1/public-videos?") || path.startsWith("/v1/storefront?") || "/purchase-advice?" in path
        val transport = if (slow) slowClient else client
        var attemptTransport = transport

        // Reuse the immutable request including its idempotency key and task revision.
        repeat(2) { attempt ->
            try {
                return attemptTransport.newCall(request).read { response ->
                    val text = response.body?.string().orEmpty()
                    if (!response.isSuccessful) {
                        val fallback = if (live && path == "/v1/health")
                            "数据库或缓存尚未就绪，请先启动本项目的 MySQL 和 Redis。"
                        else "请求失败（HTTP ${response.code}）"
                        throw failure(response.code, text, "HTTP_${response.code}", fallback)
                    }
                    text
                }
            } catch (e: IOException) {
                if (attempt != 0 || (e is ApiException && e.status !in listOf(429, 503))) throw e
                // USB/ADB loopback forwarding can retain several idle, stale sockets.
                // Only the already permitted second read attempt uses an independent
                // pool. Auth/session, URL, deadlines and security checks stay intact;
                // HTTP error handling, external hosts and mutating requests are unchanged.
                if (needsFreshLoopbackRead(method, request.url.host, e)) {
                    attemptTransport = transport.newBuilder()
                        .connectionPool(ConnectionPool(0, 1, TimeUnit.SECONDS))
                        .build()
                }
                delay(250)
            }
        }
        throw IOException("请求未完成")
    }

    // Screenshot upload/extraction uses a distinct timeout and no automatic retry.
    suspend fun screenshotBytes(method: String, path: String, body: RequestBody? = null): ByteArray {
        val request = Request.Builder()
            .url(base + "/v1/live" + path)
            .header("X-Client-Session", sessionId)
            .method(method, body)
            .build()
        return screenshotClient.newCall(request).read { response ->
            val limit = 10L * 1024 * 1024
            // Bound chunked replies before allocating an unbounded byte array.
            val bytes = response.peekBody(limit + 1).bytes()
            if (bytes.size > limit) throw ContractException("截图响应超出大小限制")
            if (!response.isSuccessful) {
                throw failure(response.code, bytes.decodeToString(), "SCREENSHOT_ERROR", "截图请求未完成")
            }
            bytes
        }
    }

    private fun failure(status: Int, text: String, code: String, message: String): ApiException {
        val error = runCatching { JsonParser.parseString(text).asJsonObject.getAsJsonObject("error") }.getOrNull()
        return ApiException(status, error?.get("code")?.asString ?: code, error?.get("message")?.asString ?: message)
    }

    private suspend fun <T> Call.read(decode: (Response) -> T): T = suspendCancellableCoroutine { continuation ->
        continuation.invokeOnCancellation { cancel() }
        enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                if (continuation.isActive) continuation.resumeWithException(e)
            }

            override fun onResponse(call: Call, response: Response) {
                try {
                    val value = response.use(decode)
                    if (continuation.isActive) continuation.resume(value)
                } catch (e: Exception) {
                    if (continuation.isActive) continuation.resumeWithException(e)
                }
            }
        })
    }
}
