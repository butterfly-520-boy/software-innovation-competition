package com.example.digitalselection.data

import com.example.digitalselection.model.*
import com.google.gson.JsonParser
import kotlinx.coroutines.delay
import kotlinx.coroutines.suspendCancellableCoroutine
import java.io.IOException
import java.net.URI
import java.net.Proxy
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody

class ApiException(val status: Int, val code: String, message: String) : IOException(message)

interface ShoppingApi {
    suspend fun agentModel():AgentModelInfo = throw UnsupportedOperationException("模型服务尚未启用")
    suspend fun startAgent(taskId:String,resultId:String,goal:String,quick:Boolean,key:String):AgentJob = throw UnsupportedOperationException("Agent尚未启用")
    suspend fun startPurchaseAgent(taskId:String,resultId:String,goal:String,key:String):AgentJob =
        throw UnsupportedOperationException("选购助手暂未启用")
    suspend fun agent(taskId:String,jobId:String?):AgentJob = throw UnsupportedOperationException("Agent尚未启用")
    suspend fun cancelAgent(taskId:String,jobId:String):AgentJob = throw UnsupportedOperationException("Agent尚未启用")
    suspend fun auditTriage(taskId: String, resultId: String): AuditTriageReport =
        throw UnsupportedOperationException("当前服务没有辅助核查")
    suspend fun audit(taskId:String,resultId:String): EvidenceAuditReport = throw UnsupportedOperationException("当前服务没有核对记录")
    suspend fun videos(taskId: String): VideoReport = throw UnsupportedOperationException("视频资料接口暂不可用")
    suspend fun storefront(refresh: Boolean, page: Int): ShelfPage = throw UnsupportedOperationException("目录暂不可用")
    suspend fun purchaseAdvice(taskId: String, resultId: String, priority: String): AgentPurchaseAdvice =
        throw UnsupportedOperationException("购买建议暂不可用")
    suspend fun publicVideos(keyword: String, rank: Boolean, refresh: Boolean): PublicVideoShelf =
        throw UnsupportedOperationException("实时测评暂不可用")
    suspend fun prices(taskId: String): PriceReport = throw UnsupportedOperationException("价格接口暂不可用")
    suspend fun reviews(taskId: String): ReviewReport = throw UnsupportedOperationException("测评接口暂不可用")
    suspend fun uploadScreenshot(bytes: ByteArray,mime: String): String = throw UnsupportedOperationException("截图上传尚未启用")
    suspend fun screenshot(assetId: String,taskId: String?,extract: Boolean=true): ScreenshotReport = throw UnsupportedOperationException("截图识别尚未启用")
    suspend fun screenshotPreview(assetId: String): ByteArray = throw UnsupportedOperationException("截图预览尚未启用")
    suspend fun attachScreenshot(task: Task?,assetId: String,ocrRevision: Int,key: String): Task = throw UnsupportedOperationException("截图资料尚未启用")
    suspend fun confirmScreenshot(task: Task,report: ScreenshotReport,review: ScreenshotReview,key: String): Task = throw UnsupportedOperationException("截图核对尚未启用")
    suspend fun checkConnection(): String
    suspend fun latestTask(): Task? = null
    suspend fun refresh(task: Task, key: String): Task = throw UnsupportedOperationException("Refresh not supported")
    suspend fun removeComparison(task: Task, alternativeId: String?, inputIndex: Int?, key: String): Task =
        throw UnsupportedOperationException("当前接口不支持移除对比内容。")
    suspend fun create(query: String, budget: String?, scenario: String, key: String): Task
    suspend fun appendProduct(task: Task, name: String, key: String): Task = append(task, name, key)
    suspend fun importShared(task: Task?, share: IncomingShare, key: String): Task =
        if (task == null) create(share.query, null, DemoScenario.SAME.wire, key)
        else append(task, share.url ?: share.query, key)
    suspend fun updateBudget(task: Task, query: String, budget: String?, key: String): Task
    suspend fun append(task: Task, text: String, key: String): Task = throw UnsupportedOperationException("Supplementary input not supported by this API")
    suspend fun confirm(task: Task, product: Product, key: String): Task
    suspend fun task(id: String): Task
    suspend fun run(id: String): Run
    suspend fun result(taskId: String, resultId: String): AnalysisResult
    suspend fun product(id: String): Product
    suspend fun evidence(taskId: String, ref: EvidenceRef): Evidence
}

class HttpShoppingApi(baseUrl: String, private val sessionId: String, private val live: Boolean = false, private val incoming: IncomingShare? = null) : ShoppingApi {
    private val base = baseUrl.trim().trimEnd('/').also {
        val uri = URI(it)
        require(uri.scheme in listOf("http", "https") && uri.host != null && uri.userInfo == null && uri.query == null && uri.fragment == null) { "请输入服务根地址，例如 http://127.0.0.1:8765" }
    }
    private val client = OkHttpClient.Builder().connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(12, TimeUnit.SECONDS).callTimeout(20, TimeUnit.SECONDS)
        .retryOnConnectionFailure(false).apply {
            if (URI(base).host in listOf("127.0.0.1", "localhost", "10.0.2.2", "::1")) proxy(Proxy.NO_PROXY)
        }.build()
    private fun safeId(value: String) = value.also { require(Regex("^[A-Za-z][A-Za-z0-9_-]{0,95}$").matches(it)) { "接口返回了无效编号" } }

    private suspend fun request(method: String, path: String, body: String? = null, key: String? = null,
                                revision: Int? = null, scenario: String? = null): String {
        var last: IOException? = null
        repeat(2) { attempt ->
            try {
                return suspendCancellableCoroutine { continuation ->
                    val builder = Request.Builder().url(base + if (live) path.replaceFirst("/v1/", "/v1/live/") else path).header("Accept", "application/json")
                        .header(if (live) "X-Client-Session" else "X-Mock-Session", sessionId)
                    key?.let { builder.header("Idempotency-Key", it) }
                    revision?.let { builder.header("If-Task-Revision", it.toString()) }
                    if (!live) scenario?.let { builder.header("X-Mock-Scenario", it) }
                    val transport = if (path.startsWith("/v1/public-videos?") || path.startsWith("/v1/storefront?") || "/purchase-advice?" in path)
                        client.newBuilder().callTimeout(78, TimeUnit.SECONDS).readTimeout(75, TimeUnit.SECONDS).build()
                    else client
                    val call = transport.newCall(builder.method(method, body?.toRequestBody("application/json; charset=utf-8".toMediaType())).build())
                    continuation.invokeOnCancellation { call.cancel() }
                    call.enqueue(object : Callback {
                        override fun onFailure(call: Call, e: IOException) { if (continuation.isActive) continuation.resumeWithException(e) }
                        override fun onResponse(call: Call, response: Response) {
                            response.use {
                                try {
                                    val text = it.body?.string() ?: ""
                                    if (!it.isSuccessful) {
                                        val error = runCatching { JsonParser.parseString(text).asJsonObject.getAsJsonObject("error") }.getOrNull()
                                        throw ApiException(it.code, error?.get("code")?.asString ?: "HTTP_${it.code}", error?.get("message")?.asString ?: if (live && path == "/v1/health") "数据库或缓存尚未就绪，请先启动本项目的 MySQL 和 Redis。" else "请求失败（HTTP ${it.code}）")
                                    }
                                    if (continuation.isActive) continuation.resume(text)
                                } catch (error: Exception) { if (continuation.isActive) continuation.resumeWithException(error) }
                            }
                        }
                    })
                }
            } catch (e: IOException) {
                if (e is ApiException && e.status !in listOf(429, 503)) throw e
                last = e
                if (attempt == 0) delay(250)
            }
        }
        throw last ?: IOException("请求未完成")
    }

    private suspend fun screenshotBytes(method: String,path: String,body: RequestBody?=null): ByteArray = suspendCancellableCoroutine { continuation ->
        val builder=Request.Builder().url(base+"/v1/live"+path).header("X-Client-Session",sessionId)
        val call=client.newBuilder().readTimeout(90,TimeUnit.SECONDS).callTimeout(100,TimeUnit.SECONDS).build().newCall(builder.method(method,body).build())
        continuation.invokeOnCancellation { call.cancel() }
        call.enqueue(object : Callback {
            override fun onFailure(call: Call,e: IOException) { if(continuation.isActive) continuation.resumeWithException(e) }
            override fun onResponse(call: Call,response: Response) { response.use {
                try {
                    val bytes=it.body?.bytes() ?: byteArrayOf()
                    if(bytes.size>10485760) throw ContractException("截图响应超出大小限制")
                    if(!it.isSuccessful) {
                        val err=runCatching { JsonParser.parseString(bytes.toString(Charsets.UTF_8)).asJsonObject.getAsJsonObject("error") }.getOrNull()
                        throw ApiException(it.code,err?.get("code")?.asString ?: "SCREENSHOT_ERROR",err?.get("message")?.asString ?: "截图请求未完成")
                    }
                    if(continuation.isActive) continuation.resume(bytes)
                } catch(e: Exception) { if(continuation.isActive) continuation.resumeWithException(e) }
            } }
        })
    }
    override suspend fun uploadScreenshot(bytes: ByteArray,mime: String): String {
        val body=MultipartBody.Builder().setType(MultipartBody.FORM).addFormDataPart("file","screenshot",bytes.toRequestBody(mime.toMediaType())).build()
        val raw=screenshotBytes("POST","/assets",body).toString(Charsets.UTF_8)
        return JsonParser.parseString(raw).asJsonObject.getAsJsonObject("data").get("asset_id").asString
    }
    override suspend fun screenshot(assetId: String,taskId: String?,extract: Boolean): ScreenshotReport {
        val suffix=taskId?.let { "?task_id=${safeId(it)}" }.orEmpty()
        val raw=screenshotBytes(if(extract) "POST" else "GET","/assets/${safeId(assetId)}/ocr$suffix",if(extract) byteArrayOf().toRequestBody(null) else null)
        return ScreenshotJson.report(raw.toString(Charsets.UTF_8))
    }
    override suspend fun screenshotPreview(assetId: String)=screenshotBytes("GET","/assets/${safeId(assetId)}/preview")
    override suspend fun attachScreenshot(task: Task?,assetId: String,ocrRevision: Int,key: String): Task {
        val body=ScreenshotJson.taskBody(assetId,ocrRevision)
        return if(task==null) ContractJson.task(request("POST","/v1/tasks",body,key)) else {
            val raw=JsonParser.parseString(request("POST","/v1/tasks/${safeId(task.id)}/inputs",body,key,task.revision)).asJsonObject
            raw.add("data",raw.getAsJsonObject("data").getAsJsonObject("task"));ContractJson.task(raw.toString())
        }
    }
    override suspend fun confirmScreenshot(task: Task,report: ScreenshotReport,review: ScreenshotReview,key: String)=ContractJson.task(request("POST","/v1/tasks/${safeId(task.id)}/screenshots/${safeId(report.assetId)}/review",ScreenshotJson.reviewBody(report.revision,review),key,task.revision))

    override suspend fun agentModel()=AgentJson.model(request("GET","/v1/agent/model"))
    override suspend fun startAgent(taskId:String,resultId:String,goal:String,quick:Boolean,key:String)=AgentJson.job(request("POST","/v1/tasks/${safeId(taskId)}/agents",AgentJson.startBody(resultId,goal,quick),key))
    override suspend fun startPurchaseAgent(taskId: String, resultId: String, goal: String, key: String): AgentJob {
        require(live && goal.isNotBlank() && goal.length <= 300)
        val body = AgentJson.startBody(resultId, goal, quick = false, purchase = true)
        return AgentJson.job(request("POST", "/v1/tasks/${safeId(taskId)}/agents", body, key))
    }
    override suspend fun agent(taskId:String,jobId:String?)=AgentJson.job(request("GET","/v1/tasks/${safeId(taskId)}/agents/${jobId?.let(::safeId) ?: "latest"}"))
    override suspend fun cancelAgent(taskId:String,jobId:String)=AgentJson.job(request("POST","/v1/tasks/${safeId(taskId)}/agents/${safeId(jobId)}/cancel","{}"))
    override suspend fun auditTriage(taskId: String, resultId: String) = ContractJson.auditTriage(
        request("GET", "/v1/tasks/${safeId(taskId)}/results/${safeId(resultId)}/audit/triage")
    )
    override suspend fun audit(taskId:String,resultId:String)=ContractJson.audit(request("GET","/v1/tasks/${safeId(taskId)}/results/${safeId(resultId)}/audit"))
    override suspend fun videos(taskId: String) = ContractJson.videos(request("GET", "/v1/tasks/${safeId(taskId)}/videos"))
    internal suspend fun startJdAuthorization(): JdAuthorizationStart =
        StorefrontJson.jdAuthorizationStart(request("POST", "/v1/jd-authorization/start", "{}"))

    internal suspend fun jdAuthorizationStatus(attempt: String): String {
        require(Regex("[0-9a-f]{32}").matches(attempt))
        return StorefrontJson.jdAuthorizationStatus(request("GET", "/v1/jd-authorization/$attempt"))
    }

    override suspend fun storefront(refresh: Boolean, page: Int): ShelfPage =
        StorefrontJson.catalogPage(request("GET", "/v1/storefront?refresh=$refresh&page=$page"))

    override suspend fun purchaseAdvice(taskId: String, resultId: String, priority: String): AgentPurchaseAdvice {
        require(priority in setOf("battery", "carry", "charging"))
        val path = "/v1/tasks/${safeId(taskId)}/results/${safeId(resultId)}/purchase-advice?priority=$priority"
        return StorefrontJson.purchaseAdvice(request("POST", path, "{}"), resultId, priority)
    }

    override suspend fun publicVideos(keyword: String, rank: Boolean, refresh: Boolean): PublicVideoShelf {
        val encoded = java.net.URLEncoder.encode(keyword.take(65), "UTF-8")
        return StorefrontJson.videoShelf(request("GET", "/v1/public-videos?keyword=$encoded&rank=$rank&refresh=$refresh"))
    }

    override suspend fun prices(taskId: String) = ContractJson.prices(request("GET", "/v1/tasks/${safeId(taskId)}/prices"))
    override suspend fun reviews(taskId: String) = ContractJson.reviews(request("GET", "/v1/tasks/${safeId(taskId)}/reviews"))
    override suspend fun checkConnection() = ContractJson.mode(request("GET", if (live) "/v1/health" else "/v1/capabilities"))
    override suspend fun latestTask(): Task? {
        val root = JsonParser.parseString(request("GET", "/v1/tasks?limit=1")).asJsonObject
        val first = root.getAsJsonObject("data").getAsJsonArray("items").firstOrNull() ?: return null
        root.add("data", first)
        return ContractJson.task(root.toString())
    }
    override suspend fun refresh(task: Task, key: String): Task {
        request("POST", "/v1/tasks/${safeId(task.id)}/runs", """{"reason":"refresh"}""", key, task.revision)
        return this.task(task.id)
    }
    override suspend fun append(task: Task, text: String, key: String): Task {
        return appendInputs(task, ContractJson.appendBody(text), key)
    }
    override suspend fun appendProduct(task: Task, name: String, key: String): Task =
        appendInputs(task, ContractJson.appendBody(name, productQuery = true), key)

    override suspend fun removeComparison(task: Task, alternativeId: String?, inputIndex: Int?, key: String): Task =
        ContractJson.task(request("POST", "/v1/tasks/${safeId(task.id)}/comparison/remove",
            ContractJson.comparisonRemoval(alternativeId, inputIndex), key, task.revision))

    override suspend fun importShared(task: Task?, share: IncomingShare, key: String): Task =
        if (task == null) ContractJson.task(request("POST", "/v1/tasks", ContractJson.createBody(share.query, null, share), key))
        else appendInputs(task, ContractJson.sharedInputs(share), key)

    private suspend fun appendInputs(task: Task, body: String, key: String): Task {
        val raw = request("POST", "/v1/tasks/${safeId(task.id)}/inputs", body, key, task.revision)
        val root = JsonParser.parseString(raw).asJsonObject
        root.add("data", root.getAsJsonObject("data").getAsJsonObject("task"))
        return ContractJson.task(root.toString())
    }
    override suspend fun create(query: String, budget: String?, scenario: String, key: String) = ContractJson.task(request("POST", "/v1/tasks", ContractJson.createBody(query, budget, if (live) incoming else null), key, scenario = scenario))
    override suspend fun updateBudget(task: Task, query: String, budget: String?, key: String) = ContractJson.task(request("PATCH", "/v1/tasks/${safeId(task.id)}", ContractJson.budgetBody(budget, query), key, task.revision))
    override suspend fun confirm(task: Task, product: Product, key: String) = ContractJson.task(request("PATCH", "/v1/tasks/${safeId(task.id)}", ContractJson.confirmationBody(product), key, task.revision))
    override suspend fun task(id: String) = ContractJson.task(request("GET", "/v1/tasks/${safeId(id)}"))
    override suspend fun run(id: String) = ContractJson.run(request("GET", "/v1/runs/${safeId(id)}"))
    override suspend fun result(taskId: String, resultId: String) = ContractJson.result(request("GET", "/v1/tasks/${safeId(taskId)}/results/${safeId(resultId)}"))
    override suspend fun product(id: String) = ContractJson.product(request("GET", "/v1/products/${safeId(id)}"))
    override suspend fun evidence(taskId: String, ref: EvidenceRef) = ContractJson.evidence(request("GET", "/v1/tasks/${safeId(taskId)}/evidence/${safeId(ref.id)}?version=${ref.version}"))
}
