package com.seetouch.app.task

import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** UI calls are off the main thread; Python owns validation, atomic writes and retrieval. */
object AgentMemory {
    open class SaveError(message: String) : IllegalStateException(message)
    class CapacityExceeded : SaveError("记忆存储空间不足，请缩短内容或清理旧记忆后重试")

    // Only known error codes get a specific message. Never display submitted text or a Python traceback.
    internal fun checked(result: JSONObject): JSONObject {
        if (result.optBoolean("ok")) return result
        when (result.optString("code")) {
            "MEMORY_CAPACITY" -> throw CapacityExceeded()
            "MEMORY_EDIT_CONFLICT" -> throw SaveError("已有相同类别、名称和内容的记忆，请直接编辑原条目")
            "MEMORY_KEYWORD_LIMIT" -> throw SaveError("同一条记忆最多 12 个关联词，请编辑原条目后再保存")
            else -> error("记忆操作失败")
        }
    }

    suspend fun command(operation: String, payload: JSONObject = JSONObject()): JSONObject = withContext(Dispatchers.IO) {
        val result = JSONObject(Python.getInstance().getModule("seetouchapp.memory_entry")
            .callAttr("command", operation, payload.toString()).toString())
        checked(result)
    }
}
