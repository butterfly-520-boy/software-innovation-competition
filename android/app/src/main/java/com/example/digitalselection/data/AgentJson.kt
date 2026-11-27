package com.example.digitalselection.data

import com.example.digitalselection.model.*
import com.google.gson.*

object AgentJson {
    private fun data(raw:String):JsonObject {
        val root=JsonParser.parseString(raw).asJsonObject
        if(root.getAsJsonObject("meta").get("data_mode").asString!="live") throw ContractException("Agent仅支持真实分析模式")
        return root.getAsJsonObject("data")
    }
    private fun info(d:JsonObject)=AgentModelInfo(d.get("ready").asBoolean,d.get("provider").asString,d.get("model").asString,d.get("inference_location").asString)
    fun model(raw:String)=info(data(raw))
    private fun counts(d:JsonObject)=d.entrySet().associate { it.key to it.value.asInt.also { v->if(v<0) throw ContractException("Agent额度字段无效") } }
    fun job(raw:String):AgentJob {
        val d=data(raw);val state=d.get("state").asString
        if(state !in setOf("queued","running","completed","needs_input","cancelled","superseded","budget_exhausted","failed")) throw ContractException("Agent状态无效")
        val events=d.getAsJsonArray("events").map { e->e.asJsonObject.let { AgentEventView(it.get("sequence").asInt,it.get("tool").asString,it.get("status").asString,it.get("message").asString) } }
        if(events.map { it.sequence } != (1..events.size).toList()) throw ContractException("Agent记录顺序无效")
        return AgentJob(d.get("job_id").asString,d.get("task_id").asString,state,d.get("base_result_id").asString,d.get("current_result_id").asString,
            d.get("goal").asString,info(d.getAsJsonObject("model")),counts(d.getAsJsonObject("usage")),counts(d.getAsJsonObject("limits")),
            events,d.getAsJsonArray("requests").map { it.asString },d.get("stop_reason")?.takeUnless { it.isJsonNull }?.asString)
    }
    fun startBody(resultId:String,goal:String,quick:Boolean):String=JsonObject().apply {
        addProperty("result_id",resultId);addProperty("goal",goal)
        add("limits",JsonObject().apply { addProperty("model_calls",if(quick)3 else 5);addProperty("tool_calls",if(quick)4 else 6);addProperty("seconds",if(quick)90 else 180);addProperty("source_reads",if(quick)2 else 4) })
    }.toString()
}
