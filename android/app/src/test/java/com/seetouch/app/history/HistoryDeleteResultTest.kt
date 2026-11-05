package com.seetouch.app.history

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class HistoryDeleteResultTest {
    @Test fun partialBatchKeepsCommittedIdsSeparateFromProtectedAndFailedRecords() {
        val result = HistoryDeleteResult.fromJson(JSONObject("""{
            "complete":false,"requested_count":4,
            "deleted_task_ids":["done","pending_cleanup"],
            "skipped_task_ids":["running"],"failed_task_ids":["missing"],
            "failures":[{"task_id":"missing","reason":"not_found"}],
            "cleanup_pending_task_ids":["pending_cleanup"],"warnings":["cleanup_pending"]
        }"""))
        assertFalse(result.complete)
        assertEquals(4, result.requestedCount)
        assertEquals(listOf("done", "pending_cleanup"), result.deletedTaskIds)
        assertEquals(listOf("running"), result.skippedTaskIds)
        assertEquals(listOf("missing"), result.failedTaskIds)
        assertEquals(HistoryDeletionFailure("missing", "not_found"), result.failures.single())
        assertEquals(listOf("pending_cleanup"), result.cleanupPendingTaskIds)
        assertFalse(result.localCleanupPending)
    }

    @Test fun protectedRecordsCanRemainAfterAnOtherwiseCompleteBatch() {
        val result = HistoryDeleteResult.fromJson(JSONObject("""{
            "complete":true,"requested_count":2,
            "deleted_task_ids":["done"],"skipped_task_ids":["waiting"]
        }"""))
        assertTrue(result.complete)
        assertEquals(listOf("waiting"), result.skippedTaskIds)
        assertTrue(result.failedTaskIds.isEmpty())
        assertTrue(result.cleanupPendingTaskIds.isEmpty())
    }
}
