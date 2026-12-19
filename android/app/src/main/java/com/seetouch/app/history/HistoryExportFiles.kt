package com.seetouch.app.history

import java.io.File
import java.nio.file.Files
import java.nio.file.LinkOption
import java.util.concurrent.TimeUnit

/** Restrict shares to completed ZIPs directly inside our dedicated cache folder. */
object HistoryExportFiles {
    fun resolve(cacheDirectory: File, suppliedPath: String): File? = runCatching {
        if (suppliedPath.isBlank()) return null
        val file = File(suppliedPath)
        if (!file.isAbsolute || file.toPath().any { it.toString() == ".." }) return null
        val root = File(cacheDirectory, "history-exports")
        if (Files.isSymbolicLink(root.toPath()) || Files.isSymbolicLink(file.toPath())) return null
        if (file.canonicalFile.parentFile != root.canonicalFile ||
            !Files.isRegularFile(file.toPath(), LinkOption.NOFOLLOW_LINKS) ||
            !file.name.matches(Regex("[A-Za-z0-9_-]+\\.zip"))) return null
        file
    }.getOrNull()

    /** Keep recent shares readable. Never touch pending .tmp files or unrelated paths. */
    fun pruneOld(cacheDirectory: File, now: Long = System.currentTimeMillis()) {
        val root = File(cacheDirectory, "history-exports")
        if (Files.isSymbolicLink(root.toPath())) return
        val cutoff = now - TimeUnit.DAYS.toMillis(1)
        root.listFiles()?.forEach { candidate ->
            if (candidate.lastModified() < cutoff) resolve(cacheDirectory, candidate.absolutePath)?.delete()
        }
    }

    fun removeForTasks(cacheDirectory: File, taskIds: Collection<String>) {
        val patterns = taskIds.filter { it.matches(Regex("[A-Za-z0-9_-]{1,120}")) }
            .map { Regex(Regex.escape(it) + "_[0-9a-f]{12}\\.zip") }
        if (patterns.isEmpty()) return
        val root = File(cacheDirectory, "history-exports")
        if (Files.isSymbolicLink(root.toPath())) return
        root.listFiles()?.forEach { candidate ->
            if (patterns.any { it.matches(candidate.name) })
                resolve(cacheDirectory, candidate.absolutePath)?.delete()
        }
    }
}
