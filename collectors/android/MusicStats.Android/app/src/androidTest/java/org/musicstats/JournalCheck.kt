package org.musicstats

import android.app.Activity
import android.app.Instrumentation
import android.os.Bundle
import android.util.Base64
import android.content.ContentValues
import org.json.JSONObject
import java.io.ByteArrayOutputStream

/** Use a separate database in targetContext so the collector journal is never modified. */
class JournalCheck : Instrumentation() {
    private var duplicate: String? = null
    override fun onCreate(arguments: Bundle?) {
        super.onCreate(arguments)
        duplicate = arguments?.getString("lan_duplicate")
        start()
    }
    override fun onStart() {
        val result = Bundle()
        try {
            duplicate?.let { fixture ->
                // Run on a fresh emulator with an event already present on the paired PC.
                val journal = Journal.get(targetContext)
                check(journal.latest() == 0L)
                val body = String(Base64.decode(fixture, Base64.DEFAULT), Charsets.UTF_8)
                journal.writableDatabase.insertOrThrow("events", null, ContentValues().apply {
                    put("body", body)
                })
                check(LanUpload.send(targetContext) == 1)
                check(LanUpload.send(targetContext) == 0)
                result.putString("result", "PASS: paired HTTPS upload, duplicate ACK, saved cursor")
                finish(Activity.RESULT_OK, result)
                return
            }
            val key = "test-" + java.util.UUID.randomUUID()
            val db = Journal(targetContext, "integration-check.db")
            db.observe(null, 0)
            val before = db.latest()
            val start = Sample(key, "Проверка", "Исполнитель", null, null, "PLAYING", 1000000)
            db.observe(start, start.at)
            db.observe(start.copy(position = 1000), start.at + 1000)
            db.close() // reopen SQLite and load the saved snapshot
            db.observe(start.copy(position = 2000), start.at + 2000)
            db.observe(start.copy(state = "PAUSED", at = start.at + 4000), start.at + 4000)
            db.observe(null, start.at + 5000)
            check(db.latest() == before + 3)
            val bytes = ByteArrayOutputStream()
            db.export(bytes)
            val lines = bytes.toString("UTF-8").lineSequence().filter { it.isNotBlank() }.takeLastThree()
            val types = lines.map { JSONObject(it).getString("event_type") }
            check(types == listOf("TRACK_STARTED", "PLAYBACK_PAUSED", "PLAYBACK_STOPPED"))
            check(JSONObject(lines.first()).isNull("position_ms"))
            db.acknowledge(key, before + 3)
            db.acknowledge(key, before + 1)
            check(db.cursor(key) == before + 3)
            val again = ByteArrayOutputStream()
            db.export(again)
            check(bytes.toByteArray().contentEquals(again.toByteArray()))
            result.putString("result", "PASS: reopen, deduplication, UTF-8 export, monotonic ACK")
            finish(Activity.RESULT_OK, result)
        } catch (e: Throwable) {
            result.putString("error", android.util.Log.getStackTraceString(e))
            finish(Activity.RESULT_CANCELED, result)
        }
    }
    private fun Sequence<String>.takeLastThree() = toList().takeLast(3)
}
