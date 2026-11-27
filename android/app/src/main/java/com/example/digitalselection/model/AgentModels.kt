package com.example.digitalselection.model

data class AgentModelInfo(val ready:Boolean,val provider:String,val model:String,val location:String)
data class AgentEventView(val sequence:Int,val tool:String,val status:String,val message:String)
data class AgentJob(val id:String,val taskId:String,val state:String,val baseResultId:String,val resultId:String,
    val goal:String,val model:AgentModelInfo,val usage:Map<String,Int>,val limits:Map<String,Int>,
    val events:List<AgentEventView>,val requests:List<String>,val reason:String?) {
    val active:Boolean get()=state in setOf("queued","running")
}
