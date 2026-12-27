package com.example.digitalselection.offline

import com.google.gson.GsonBuilder
import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption

/** One bounded checkpoint in noBackupFilesDir. Personal shopping snapshots never enter this store. */
internal class GapReportStore(root: File) {
    private val file = File(root, "field-check-v1.json")
    private val gson = GsonBuilder().serializeNulls().create()

    @Synchronized
    fun save(report: GapReport, suite: GapSuite) {
        validate(report, suite)
        val temp = File(file.parentFile, file.name + ".pending")
        val bytes = gson.toJson(report).toByteArray()
        require(bytes.size < 1_000_000)
        temp.writeBytes(bytes)
        Files.move(temp.toPath(), file.toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE)
    }

    @Synchronized
    fun restore(loadSuite: (String) -> GapSuite): GapReport? = runCatching {
        require(file.length() in 1..999_999)
        val saved = gson.fromJson(file.readText(), GapReport::class.java)
        require(saved.suite in setOf("gap_benchmark.json", "gap_holdout.json"))
        validate(saved, loadSuite(saved.suite))
        if (saved.status == "running") saved.copy(status = "interrupted") else saved
    }.getOrNull()

    private fun validate(report: GapReport, suite: GapSuite) {
        require(report.suite == suite.name && report.sha256 == suite.hash && report.labelOrigin == suite.labelOrigin)
        require(report.requested == 5 || report.requested == suite.cases.size)
        require(report.rows.size <= report.requested && report.requested <= suite.cases.size)
        require(report.status in setOf("running", "finished", "cancelled", "error", "interrupted"))
        require(report.status != "finished" || report.rows.size == report.requested)
        for ((index, row) in report.rows.withIndex()) {
            require(row.case == suite.cases[index])
            require((row.model != null) == (report.modelName != null))
            for (attempt in listOfNotNull(row.rule, row.model)) {
                require(attempt.nanos >= 0 && (attempt.missing == null) == (attempt.error != null))
                require(row.case.input.required.containsAll(attempt.missing.orEmpty()))
            }
        }
    }
}
