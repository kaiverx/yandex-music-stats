package org.musicstats

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URI
import java.util.concurrent.Executors
import java.util.concurrent.Future

object Upload {
    fun endpoint(raw: String): String {
        val url = URI(raw.trim().trimEnd('/'))
        require(url.host != null && url.userInfo == null && url.query == null && url.fragment == null &&
            (url.scheme == "https" || (url.scheme == "http" && url.host in listOf("localhost", "127.0.0.1")))) {
            "Введите HTTPS-адрес или http://127.0.0.1:8000 для USB"
        }
        return url.toASCIIString()
    }

    fun send(context: Context, base: String, limit: Int = Int.MAX_VALUE,
             open: () -> HttpURLConnection = {
                 URI(base + "/api/v1/events").toURL().openConnection() as HttpURLConnection
             }): Int {
        val journal = Journal.get(context)
        val until = journal.latest()
        var after = journal.cursor(base)
        var sent = 0
        while (after < until && sent < limit) {
            val rows = journal.batch(after, until)
            check(rows.isNotEmpty())
            for ((seq, text) in rows) {
                if (Thread.currentThread().isInterrupted) throw InterruptedException()
                val connection = open()
                try {
                    connection.requestMethod = "POST"
                    connection.instanceFollowRedirects = false
                    connection.connectTimeout = 5_000
                    connection.readTimeout = 8_000
                    connection.doOutput = true
                    connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                    connection.outputStream.use { it.write(text.toByteArray(Charsets.UTF_8)) }
                    check(connection.responseCode == 200) { "HTTP " + connection.responseCode }
                    val ack = connection.inputStream.bufferedReader().use { JSONObject(it.readText()) }
                    check(ack.getString("event_id") == JSONObject(text).getString("event_id") &&
                        ack.getString("status") in listOf("saved", "duplicate")) { "Неизвестный ответ сервера" }
                    journal.acknowledge(base, seq)
                    after = seq
                    if (++sent == limit) break
                } finally { connection.disconnect() }
            }
        }
        return sent
    }

    fun schedule(context: Context, enabled: Boolean) {
        val scheduler = context.getSystemService(JobScheduler::class.java)
        if (!enabled) { scheduler.cancel(781); return }
        val job = JobInfo.Builder(781, ComponentName(context, UploadJob::class.java))
            .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPersisted(true)
            .setPeriodic(15 * 60_000L).build()
        check(scheduler.schedule(job) == JobScheduler.RESULT_SUCCESS) { "Android отклонил фоновую задачу" }
    }
}

class UploadJob : JobService() {
    private val executor = Executors.newSingleThreadExecutor()
    private var task: Future<*>? = null
    override fun onStartJob(params: JobParameters): Boolean {
        val prefs = getSharedPreferences("settings", MODE_PRIVATE)
        val base = prefs.getString("endpoint", "").orEmpty()
        if (base.isEmpty()) return false
        task = executor.submit {
            try {
                Upload.send(this, base, 128)
                prefs.edit().putString("upload", "Фоновый обмен завершён").apply()
            } catch (e: Exception) {
                prefs.edit().putString("upload", "Обмен отложен: " + e.localizedMessage).apply()
            }
            if (!Thread.currentThread().isInterrupted) jobFinished(params, false)
        }
        return true
    }
    override fun onStopJob(params: JobParameters): Boolean { task?.cancel(true); return true }
    override fun onDestroy() { executor.shutdownNow(); super.onDestroy() }
}
