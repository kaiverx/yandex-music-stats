package org.musicstats

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONObject
import java.io.OutputStream
import java.time.Instant
import java.util.UUID

private fun JSONObject.stringOrNull(key: String) = if (isNull(key)) null else getString(key)
private fun JSONObject.longOrNull(key: String) = if (isNull(key)) null else getLong(key)

private fun Sample.json() = JSONObject().apply {
    put("track_id", id ?: JSONObject.NULL)
    put("title", title ?: JSONObject.NULL)
    put("artist", artist ?: JSONObject.NULL)
    put("position_ms", position ?: JSONObject.NULL)
    put("duration_ms", duration ?: JSONObject.NULL)
    put("playback_state", state)
    put("occurred_at", Instant.ofEpochMilli(at).toString())
}

private fun decode(body: String): Sample = JSONObject(body).run {
    Sample(stringOrNull("track_id"), stringOrNull("title"), stringOrNull("artist"),
        longOrNull("position_ms"), longOrNull("duration_ms"), getString("playback_state"),
        Instant.parse(getString("occurred_at")).toEpochMilli())
}

class Journal internal constructor(context: Context, name: String = "musicstats.db") : SQLiteOpenHelper(context, name, null, 1) {
    companion object {
        @Volatile private var instance: Journal? = null
        fun get(context: Context): Journal = instance ?: synchronized(this) {
            instance ?: Journal(context.applicationContext).also { instance = it }
        }
    }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE events(seq INTEGER PRIMARY KEY, body TEXT NOT NULL)")
        db.execSQL("CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT NOT NULL)")
        db.execSQL("CREATE TABLE uploads(endpoint TEXT PRIMARY KEY, seq INTEGER NOT NULL)")
        db.execSQL("INSERT INTO meta VALUES('device', ?)", arrayOf("android-" + UUID.randomUUID()))
    }
    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) =
        error("Unsupported schema upgrade")

    private fun meta(db: SQLiteDatabase, key: String) =
        db.rawQuery("SELECT v FROM meta WHERE k=?", arrayOf(key)).use { if (it.moveToFirst()) it.getString(0) else null }

    fun observe(sample: Sample?, time: Long) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            val previous = meta(db, "snapshot")?.let(::decode)
            val change = transition(previous, sample, time)
            for (edge in change.edges) {
                val body = edge.sample.json().apply {
                    put("event_id", UUID.randomUUID().toString())
                    put("device_id", meta(db, "device"))
                    put("source", "yandex_music")
                    put("event_type", edge.type)
                }
                db.insertOrThrow("events", null, ContentValues().apply { put("body", body.toString()) })
            }
            if (change.next != previous) {
                if (change.next == null) db.delete("meta", "k='snapshot'", null)
                else db.execSQL("INSERT OR REPLACE INTO meta VALUES('snapshot', ?)", arrayOf(change.next.json().toString()))
            }
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
    }

    fun latest(): Long = readableDatabase.rawQuery("SELECT COALESCE(MAX(seq),0) FROM events", null)
        .use { it.moveToFirst(); it.getLong(0) }

    fun cursor(endpoint: String): Long = readableDatabase.rawQuery("SELECT seq FROM uploads WHERE endpoint=?", arrayOf(endpoint))
        .use { if (it.moveToFirst()) it.getLong(0) else 0L }

    fun acknowledge(endpoint: String, seq: Long) {
        writableDatabase.execSQL("INSERT OR REPLACE INTO uploads VALUES(?, MAX(?, COALESCE((SELECT seq FROM uploads WHERE endpoint=?),0)))",
            arrayOf<Any>(endpoint, seq, endpoint))
    }

    fun batch(after: Long, until: Long): List<Pair<Long, String>> {
        val rows = mutableListOf<Pair<Long, String>>()
        readableDatabase.rawQuery("SELECT seq,body FROM events WHERE seq>? AND seq<=? ORDER BY seq LIMIT 64",
            arrayOf(after.toString(), until.toString())).use { while (it.moveToNext()) rows += it.getLong(0) to it.getString(1) }
        return rows
    }

    fun export(stream: OutputStream): Int {
        val until = latest()
        var after = 0L
        var count = 0
        stream.bufferedWriter(Charsets.UTF_8).use { writer ->
            while (after < until) {
                val rows = batch(after, until)
                check(rows.isNotEmpty())
                for ((seq, body) in rows) {
                    writer.write(body)
                    writer.write(10)
                    after = seq
                    count++
                }
            }
        }
        return count
    }
}
