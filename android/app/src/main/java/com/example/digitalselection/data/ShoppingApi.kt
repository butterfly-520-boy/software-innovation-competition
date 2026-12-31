package com.example.digitalselection.data

import com.example.digitalselection.model.*
import com.google.gson.JsonParser
import java.io.IOException
import okhttp3.MultipartBody
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody

class ApiException(val status: Int, val code: String, message: String) : IOException(message)

/** Existing callers can still create one API. Workflows accept only the capabilities they use. */
interface ShoppingApi : TaskApi, AgentApi, AnalysisReportsApi, CatalogueApi, ScreenshotApi

interface AgentApi {
    suspend fun agentModel():AgentModelInfo = throw UnsupportedOperationException("模型服务尚未启用")
    suspend fun startAgent(taskId:String,resultId:String,goal:String,quick:Boolean,key:String):AgentJob = throw UnsupportedOperationException("Agent尚未启用")
    suspend fun startPurchaseAgent(taskId:String,resultId:String,goal:String,key:String):AgentJob =
        throw UnsupportedOperationException("选购助手暂未启用")
    suspend fun startPurchaseAgent(taskId:String,resultId:String,goal:String,key:String,confirmedQuotes:List<AgentQuote>):AgentJob =
        throw UnsupportedOperationException("当前服务不支持京东核价")
    suspend fun continuePurchase(taskId:String,resultId:String,goal:String,key:String,previousJobId:String,quotes:List<AgentQuote>):AgentJob =
        throw UnsupportedOperationException("当前服务不支持继续追问")
    suspend fun agent(taskId:String,jobId:String?):AgentJob = throw UnsupportedOperationException("Agent尚未启用")
    suspend fun cancelAgent(taskId:String,jobId:String):AgentJob = throw UnsupportedOperationException("Agent尚未启用")
}

interface AnalysisReportsApi {
    suspend fun auditTriage(taskId: String, resultId: String): AuditTriageReport =
        throw UnsupportedOperationException("当前服务没有辅助核查")
    suspend fun audit(taskId:String,resultId:String): EvidenceAuditReport = throw UnsupportedOperationException("当前服务没有核对记录")
    suspend fun videos(taskId: String): VideoReport = throw UnsupportedOperationException("视频资料接口暂不可用")
    suspend fun prices(taskId: String): PriceReport = throw UnsupportedOperationException("价格接口暂不可用")
    suspend fun reviews(taskId: String): ReviewReport = throw UnsupportedOperationException("测评接口暂不可用")
}

interface CatalogueApi {
    suspend fun storefront(refresh: Boolean, page: Int): ShelfPage = throw UnsupportedOperationException("目录暂不可用")
    suspend fun purchaseAdvice(taskId: String, resultId: String, priority: String): AgentPurchaseAdvice =
        throw UnsupportedOperationException("购买建议暂不可用")
    suspend fun publicVideos(keyword: String, rank: Boolean, refresh: Boolean): PublicVideoShelf =
        throw UnsupportedOperationException("实时测评暂不可用")
}

interface ScreenshotApi {
    suspend fun uploadScreenshot(bytes: ByteArray,mime: String): String = throw UnsupportedOperationException("截图上传尚未启用")
    suspend fun screenshot(assetId: String,taskId: String?,extract: Boolean=true): ScreenshotReport = throw UnsupportedOperationException("截图识别尚未启用")
    suspend fun screenshotPreview(assetId: String): ByteArray = throw UnsupportedOperationException("截图预览尚未启用")
    suspend fun attachScreenshot(task: Task?,assetId: String,ocrRevision: Int,key: String): Task = throw UnsupportedOperationException("截图资料尚未启用")
    suspend fun confirmScreenshot(task: Task,report: ScreenshotReport,review: ScreenshotReview,key: String): Task = throw UnsupportedOperationException("截图核对尚未启用")
}

interface TaskApi : TaskReader {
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
}

interface TaskReader {
    suspend fun task(id: String): Task
    suspend fun run(id: String): Run
    suspend fun result(taskId: String, resultId: String): AnalysisResult
    suspend fun product(id: String): Product
    suspend fun evidence(taskId: String, ref: EvidenceRef): Evidence
}

class HttpShoppingApi(
    baseUrl: String,
    sessionId: String,
    private val live: Boolean = false,
    private val incoming: IncomingShare? = null,
) : ShoppingApi {
    private val http = ShoppingTransport(baseUrl, sessionId, live)
    private val idFormat = Regex("^[A-Za-z][A-Za-z0-9_-]{0,95}$")

    private fun safeId(value: String) = value.also {
        require(idFormat.matches(it)) { "接口返回了无效编号" }
    }

    override suspend fun uploadScreenshot(bytes: ByteArray,mime: String): String {
        val body=MultipartBody.Builder().setType(MultipartBody.FORM).addFormDataPart("file","screenshot",bytes.toRequestBody(mime.toMediaType())).build()
        val raw=http.screenshotBytes("POST","/assets",body).toString(Charsets.UTF_8)
        return JsonParser.parseString(raw).asJsonObject.getAsJsonObject("data").get("asset_id").asString
    }
    override suspend fun screenshot(assetId: String,taskId: String?,extract: Boolean): ScreenshotReport {
        val suffix=taskId?.let { "?task_id=${safeId(it)}" }.orEmpty()
        val raw=http.screenshotBytes(if(extract) "POST" else "GET","/assets/${safeId(assetId)}/ocr$suffix",if(extract) byteArrayOf().toRequestBody(null) else null)
        return ScreenshotJson.report(raw.toString(Charsets.UTF_8))
    }
    override suspend fun screenshotPreview(assetId: String)=http.screenshotBytes("GET","/assets/${safeId(assetId)}/preview")
    override suspend fun attachScreenshot(task: Task?, assetId: String, ocrRevision: Int, key: String): Task {
        val body = ScreenshotJson.taskBody(assetId, ocrRevision)
        return if (task == null) ContractJson.task(http.request("POST", "/v1/tasks", body, key))
        else appendInputs(task, body, key)
    }

    override suspend fun confirmScreenshot(task: Task,report: ScreenshotReport,review: ScreenshotReview,key: String)=ContractJson.task(http.request("POST","/v1/tasks/${safeId(task.id)}/screenshots/${safeId(report.assetId)}/review",ScreenshotJson.reviewBody(report.revision,review),key,task.revision))

    override suspend fun agentModel()=AgentJson.model(http.request("GET","/v1/agent/model"))
    override suspend fun startAgent(taskId:String,resultId:String,goal:String,quick:Boolean,key:String)=AgentJson.job(http.request("POST","/v1/tasks/${safeId(taskId)}/agents",AgentJson.startBody(resultId,goal,quick),key))
    override suspend fun startPurchaseAgent(taskId: String, resultId: String, goal: String, key: String): AgentJob =
        startPurchaseAgent(taskId, resultId, goal, key, emptyList())

    override suspend fun startPurchaseAgent(taskId: String, resultId: String, goal: String, key: String,
                                            confirmedQuotes: List<AgentQuote>): AgentJob {
        require(live && goal.isNotBlank() && goal.length <= 300)
        val body = AgentJson.startBody(resultId, goal, quick = false, purchase = true, confirmedQuotes = confirmedQuotes)
        return AgentJson.job(http.request("POST", "/v1/tasks/${safeId(taskId)}/agents", body, key))
    }
    override suspend fun continuePurchase(taskId:String,resultId:String,goal:String,key:String,previousJobId:String,quotes:List<AgentQuote>):AgentJob {
        require(live && goal.isNotBlank() && goal.length <= 300)
        val body = AgentJson.startBody(resultId, goal, false, true, quotes, safeId(previousJobId))
        return AgentJson.job(http.request("POST","/v1/tasks/${safeId(taskId)}/agents",body,key))
    }
    override suspend fun agent(taskId:String,jobId:String?)=AgentJson.job(http.request("GET","/v1/tasks/${safeId(taskId)}/agents/${jobId?.let(::safeId) ?: "latest"}"))
    override suspend fun cancelAgent(taskId:String,jobId:String)=AgentJson.job(http.request("POST","/v1/tasks/${safeId(taskId)}/agents/${safeId(jobId)}/cancel","{}"))
    override suspend fun auditTriage(taskId: String, resultId: String) = ContractJson.auditTriage(
        http.request("GET", "/v1/tasks/${safeId(taskId)}/results/${safeId(resultId)}/audit/triage")
    )
    override suspend fun audit(taskId:String,resultId:String)=ContractJson.audit(http.request("GET","/v1/tasks/${safeId(taskId)}/results/${safeId(resultId)}/audit"))
    override suspend fun videos(taskId: String) = ContractJson.videos(http.request("GET", "/v1/tasks/${safeId(taskId)}/videos"))
    internal suspend fun startJdAuthorization(): JdAuthorizationStart =
        StorefrontJson.jdAuthorizationStart(http.request("POST", "/v1/jd-authorization/start", "{}"))

    internal suspend fun jdAuthorizationStatus(attempt: String): String {
        require(Regex("[0-9a-f]{32}").matches(attempt))
        return StorefrontJson.jdAuthorizationStatus(http.request("GET", "/v1/jd-authorization/$attempt"))
    }

    override suspend fun storefront(refresh: Boolean, page: Int): ShelfPage =
        StorefrontJson.catalogPage(http.request("GET", "/v1/storefront?refresh=$refresh&page=$page"))

    override suspend fun purchaseAdvice(taskId: String, resultId: String, priority: String): AgentPurchaseAdvice {
        require(priority in setOf("battery", "carry", "charging"))
        val path = "/v1/tasks/${safeId(taskId)}/results/${safeId(resultId)}/purchase-advice?priority=$priority"
        return StorefrontJson.purchaseAdvice(http.request("POST", path, "{}"), resultId, priority)
    }

    override suspend fun publicVideos(keyword: String, rank: Boolean, refresh: Boolean): PublicVideoShelf {
        val encoded = java.net.URLEncoder.encode(keyword.take(65), "UTF-8")
        return StorefrontJson.videoShelf(http.request("GET", "/v1/public-videos?keyword=$encoded&rank=$rank&refresh=$refresh"))
    }

    override suspend fun prices(taskId: String) = ContractJson.prices(http.request("GET", "/v1/tasks/${safeId(taskId)}/prices"))
    override suspend fun reviews(taskId: String) = ContractJson.reviews(http.request("GET", "/v1/tasks/${safeId(taskId)}/reviews"))
    override suspend fun checkConnection() = ContractJson.mode(http.request("GET", if (live) "/v1/health" else "/v1/capabilities"))
    override suspend fun latestTask(): Task? {
        val root = JsonParser.parseString(http.request("GET", "/v1/tasks?limit=1")).asJsonObject
        val first = root.getAsJsonObject("data").getAsJsonArray("items").firstOrNull() ?: return null
        root.add("data", first)
        return ContractJson.task(root.toString())
    }
    override suspend fun refresh(task: Task, key: String): Task {
        http.request("POST", "/v1/tasks/${safeId(task.id)}/runs", """{"reason":"refresh"}""", key, task.revision)
        return this.task(task.id)
    }
    override suspend fun append(task: Task, text: String, key: String): Task {
        return appendInputs(task, ContractJson.appendBody(text), key)
    }
    override suspend fun appendProduct(task: Task, name: String, key: String): Task =
        appendInputs(task, ContractJson.appendBody(name, productQuery = true), key)

    override suspend fun removeComparison(task: Task, alternativeId: String?, inputIndex: Int?, key: String): Task =
        ContractJson.task(http.request("POST", "/v1/tasks/${safeId(task.id)}/comparison/remove",
            ContractJson.comparisonRemoval(alternativeId, inputIndex), key, task.revision))

    override suspend fun importShared(task: Task?, share: IncomingShare, key: String): Task =
        if (task == null) ContractJson.task(http.request("POST", "/v1/tasks", ContractJson.createBody(share.query, null, share), key))
        else appendInputs(task, ContractJson.sharedInputs(share), key)

    private suspend fun appendInputs(task: Task, body: String, key: String): Task {
        val raw = http.request("POST", "/v1/tasks/${safeId(task.id)}/inputs", body, key, task.revision)
        val root = JsonParser.parseString(raw).asJsonObject
        root.add("data", root.getAsJsonObject("data").getAsJsonObject("task"))
        return ContractJson.task(root.toString())
    }
    override suspend fun create(query: String, budget: String?, scenario: String, key: String) = ContractJson.task(http.request("POST", "/v1/tasks", ContractJson.createBody(query, budget, if (live) incoming else null), key, scenario = scenario))
    override suspend fun updateBudget(task: Task, query: String, budget: String?, key: String) = ContractJson.task(http.request("PATCH", "/v1/tasks/${safeId(task.id)}", ContractJson.budgetBody(budget, query), key, task.revision))
    override suspend fun confirm(task: Task, product: Product, key: String) = ContractJson.task(http.request("PATCH", "/v1/tasks/${safeId(task.id)}", ContractJson.confirmationBody(product), key, task.revision))
    override suspend fun task(id: String) = ContractJson.task(http.request("GET", "/v1/tasks/${safeId(id)}"))
    override suspend fun run(id: String) = ContractJson.run(http.request("GET", "/v1/runs/${safeId(id)}"))
    override suspend fun result(taskId: String, resultId: String) = ContractJson.result(http.request("GET", "/v1/tasks/${safeId(taskId)}/results/${safeId(resultId)}"))
    override suspend fun product(id: String) = ContractJson.product(http.request("GET", "/v1/products/${safeId(id)}"))
    override suspend fun evidence(taskId: String, ref: EvidenceRef) = ContractJson.evidence(http.request("GET", "/v1/tasks/${safeId(taskId)}/evidence/${safeId(ref.id)}?version=${ref.version}"))
}
