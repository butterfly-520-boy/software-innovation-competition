package com.example.digitalselection.model
data class TriagePair(val metric: String, val refs: List<EvidenceRef>, val products: List<String>,
                      val priority: String, val modelLabel: String)
data class AuditTriageReport(val taskId: String, val resultId: String, val modelId: String,
                             val items: List<TriagePair>, val truncated: Boolean)

data class AuditRecordView(val alternativeId:String,val ref:EvidenceRef,val display:String,val converted:Boolean)
data class AuditGroupView(val title:String,val status:String,val reasons:List<String>,val context:List<String>,val missing:List<String>,val records:List<AuditRecordView>,
                          val metricId: String = "", val rawConditions: Map<String, String> = emptyMap())
data class AuditActionView(val kind:String,val message:String)
data class EvidenceAuditReport(val taskId:String,val runId:String,val revision:Int,val resultId:String,val counts:Map<String,Int>,val groups:List<AuditGroupView>,val actions:List<AuditActionView>)
