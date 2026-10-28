package com.seetouch.app.history

import java.io.File
import java.util.concurrent.TimeUnit
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class HistoryExportFilesTest {
    @get:Rule val temporary = TemporaryFolder()

    @Test fun sharingResolvesOnlyCompletedZipFilesInTheExportCache() {
        val cache = temporary.newFolder("cache")
        val root = File(cache, "history-exports").apply { mkdirs() }
        val zip = File(root, "task_1_abcdef.zip").apply { writeText("zip") }
        val pending = File(root, "task_1.zip.tmp").apply { writeText("pending") }
        val other = File(cache, "private.zip").apply { writeText("private") }
        assertEquals(zip, HistoryExportFiles.resolve(cache, zip.absolutePath))
        assertNull(HistoryExportFiles.resolve(cache, pending.absolutePath))
        assertNull(HistoryExportFiles.resolve(cache, other.absolutePath))
        assertNull(HistoryExportFiles.resolve(cache, File(root, "../private.zip").absolutePath))
        assertNull(HistoryExportFiles.resolve(cache, "task_1_abcdef.zip"))
    }

    @Test fun cachePruningKeepsRecentSharesAndPendingExports() {
        val cache = temporary.newFolder("prune")
        val root = File(cache, "history-exports").apply { mkdirs() }
        val now = System.currentTimeMillis()
        val old = File(root, "old.zip").apply { writeText("old"); setLastModified(now - TimeUnit.DAYS.toMillis(2)) }
        val recent = File(root, "recent.zip").apply { writeText("recent") }
        val pending = File(root, "pending.zip.tmp").apply { writeText("pending"); setLastModified(now - TimeUnit.DAYS.toMillis(2)) }
        val unrelated = File(cache, "outside.zip").apply { writeText("keep"); setLastModified(now - TimeUnit.DAYS.toMillis(2)) }
        HistoryExportFiles.pruneOld(cache, now)
        assertFalse(old.exists())
        assertTrue(recent.exists())
        assertTrue(pending.exists())
        assertTrue(unrelated.exists())
    }

    @Test fun deletingHistoryRemovesOnlyThatTasksCompletedCachedShares() {
        val cache = temporary.newFolder("remove")
        val root = File(cache, "history-exports").apply { mkdirs() }
        val selected = File(root, "task_1_012345abcdef.zip").apply { writeText("remove") }
        val other = File(root, "task_10_012345abcdef.zip").apply { writeText("keep") }
        val similar = File(root, "task_1_extra_012345abcdef.zip").apply { writeText("keep") }
        val pending = File(root, "task_1_012345abcdef.zip.tmp").apply { writeText("pending") }
        val outside = File(cache, "task_1_012345abcdef.zip").apply { writeText("external-copy") }
        HistoryExportFiles.removeForTasks(cache, listOf("task_1", "../task_10"))
        assertFalse(selected.exists())
        assertTrue(other.exists())
        assertTrue(similar.exists())
        assertTrue(pending.exists())
        assertTrue(outside.exists())
    }
}
