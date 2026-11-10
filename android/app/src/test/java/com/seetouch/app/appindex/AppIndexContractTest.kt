package com.seetouch.app.appindex

import com.seetouch.app.export.FileAppIndexExporter
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.io.IOException

class AppIndexContractTest {
    @get:Rule val temporary = TemporaryFolder()

    @Test fun indexPreservesLaunchTargetsAndNullableVersionWithoutCollapsingSameNamedApps() {
        val entries = listOf(
            AppEntry("时钟", "com.example.clock.one", "Clock", null, 1, false, 100, 200),
            AppEntry("时钟", "com.example.clock.two", "ClockTwo", "2.0", 2, true, 300, 400),
        )
        val payload = AppIndexJson.serialize(entries)
        assertEquals(1, payload.getInt("schema_version"))
        assertEquals(2, payload.getInt("count"))
        assertTrue(payload.getString("generated_at").endsWith("Z"))
        val apps = payload.getJSONArray("apps")
        assertTrue(apps.getJSONObject(0).isNull("version_name"))
        assertEquals("com.example.clock.one", apps.getJSONObject(0).getString("package"))
        assertEquals("ClockTwo", apps.getJSONObject(1).getString("activity"))
        assertTrue(apps.getJSONObject(1).getBoolean("system"))
        assertEquals(400L, apps.getJSONObject(1).getLong("last_update_time"))
    }

    @Test fun exportDoneMarkerBindsTheCompleteJsonToTheRequestThatProducedIt() {
        val directory = temporary.newFolder("index")
        File(directory, FileAppIndexExporter.DONE_FILE_NAME).writeText("stale request")
        val exporter = FileAppIndexExporter(directory, "request-123")
        exporter.export(JSONObject().put("count", 2).put("generated_at", "now").put("apps", org.json.JSONArray()))
        assertEquals("file", exporter.name)
        assertEquals(2, JSONObject(exporter.outputFile.readText()).getInt("count"))
        val done = JSONObject(exporter.doneFile.readText())
        assertEquals("request-123", done.getString("request_id"))
        assertEquals("ok", done.getString("status"))
        assertFalse(File(directory, FileAppIndexExporter.TMP_FILE_NAME).exists())
    }

    @Test fun exportFailureCannotCreateAnOkMarker() {
        val blocked = temporary.newFile("directory-is-a-file")
        val exporter = FileAppIndexExporter(blocked, "request-failed")
        assertThrows(IOException::class.java) { exporter.export(JSONObject()) }
        assertFalse(exporter.doneFile.exists())
    }
}
