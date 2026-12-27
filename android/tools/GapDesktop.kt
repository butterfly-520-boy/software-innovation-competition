import com.example.digitalselection.offline.*
import com.google.gson.GsonBuilder
import com.google.gson.JsonParser
import java.io.File
import java.net.HttpURLConnection
import java.net.Proxy
import java.net.URI

// Desktop diagnostic only. The phone uses JNI + GBNF, not this local HTTP transport.
private val gson = GsonBuilder().serializeNulls().setPrettyPrinting().create()
private const val model = "qwen3:4b"
private fun generate(input: GapInput?): String {
    val conn = URI.create("http://127.0.0.1:11434/api/generate").toURL().openConnection(Proxy.NO_PROXY) as HttpURLConnection
    try {
        conn.connectTimeout = 4000
        conn.readTimeout = 60000
        conn.instanceFollowRedirects = false
        conn.requestMethod = "POST"
        conn.doOutput = true
        conn.setRequestProperty("Content-Type","application/json")
        val body = mutableMapOf<String,Any>("model" to model, "stream" to false, "raw" to true,
            "keep_alive" to "5m", "options" to mapOf("temperature" to 0, "num_predict" to 128, "num_ctx" to 2048))
        if (input != null) {
            body["prompt"] = GapCheck.prompt(input)
            body["format"] = mapOf("type" to "object", "properties" to input.required.associateWith { mapOf("type" to "boolean") },
                "required" to input.required, "additionalProperties" to false)
        }
        conn.outputStream.use { it.write(gson.toJson(body).toByteArray()) }
        val response = conn.inputStream.bufferedReader().use { JsonParser.parseReader(it).asJsonObject }
        return response["response"].asString
    } finally { conn.disconnect() }
}

suspend fun main(args: Array<String>) {
    val source = File(args.first())
    val file = File(args[1])
    val suite = GapSuite.parse(source.name, source.readBytes())
    val useModel = "--model" in args
    val start = System.nanoTime()
    if (useModel) generate(null)
    val load = System.nanoTime() - start
    var report = GapReport(source.name, suite.hash, suite.labelOrigin, "Desktop JVM / Ollama (not Android)",
        if (useModel) model else null, if (useModel) load else null, suite.cases.size)
    for (item in suite.cases) {
        val rule = measureGaps { GapCheck.rules(item.input) }
        val modelResult = if (useModel) measureGaps { GapCheck.decode(item.input, generate(item.input)) } else null
        val row = GapRow(item, rule, modelResult)
        report = report.copy(rows = report.rows + row)
        file.writeText(gson.toJson(report.export()))
    }
    report = report.copy(status = "finished")
    file.writeText(gson.toJson(report.export()))
    println(suite.name + " " + suite.hash)
    println(report.export().minus("run"))
}
