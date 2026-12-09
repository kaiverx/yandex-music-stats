package org.musicstats

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.View
import android.widget.*
import java.util.concurrent.Executors

class MainActivity : Activity() {
    private val io = Executors.newSingleThreadExecutor()
    private val handler = Handler(Looper.getMainLooper())
    private val prefs by lazy { getSharedPreferences("settings", MODE_PRIVATE) }
    private lateinit var counts: TextView
    private lateinit var message: TextView
    private lateinit var address: EditText
    private lateinit var sync: Button
    private val refresh = object : Runnable {
        override fun run() {
            val store = Journal.get(this@MainActivity)
            val base = prefs.getString("endpoint", "").orEmpty()
            val total = store.latest()
            counts.text = listOf(prefs.getString("listener", "Ожидаю доступа к уведомлениям"),
                "Событий на телефоне: " + total,
                if (base.isBlank()) "Фоновый обмен выключен" else "Ожидают отправки: " + (total - store.cursor(base)),
                prefs.getString("upload", "")).filterNot { it.isNullOrBlank() }.joinToString("\n")
            handler.postDelayed(this, 2500)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val pad = (20 * resources.displayMetrics.density).toInt()
            setPadding(pad, pad, pad, pad)
        }
        val scroll = ScrollView(this).apply { addView(column); fitsSystemWindows = true }
        scroll.setOnApplyWindowInsetsListener { v, insets ->
            @Suppress("DEPRECATION")
            v.setPadding(0, insets.systemWindowInsetTop, 0, insets.systemWindowInsetBottom)
            insets
        }
        setContentView(scroll)
        fun label(text: String, size: Float): TextView = TextView(this).apply {
            this.text = text; textSize = size; column.addView(this)
        }
        fun button(text: String, action: () -> Unit): Button = Button(this).apply {
            this.text = text; setOnClickListener { action() }; column.addView(this)
        }
        label("MusicStats", 30f)
        counts = label("", 17f)
        button("Доступ к уведомлениям") { startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) }
        button("Экспорт истории в JSONL") {
            startActivityForResult(Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
                addCategory(Intent.CATEGORY_OPENABLE)
                type = "application/octet-stream"
                putExtra(Intent.EXTRA_TITLE, "musicstats-" + java.time.LocalDate.now() + ".jsonl")
            }, 1)
        }
        sync = button("Отправить на ПК по Wi-Fi") {
            message.text = "Ищу ПК в локальной сети…"
            runIO {
                val sent = LanUpload.send(this)
                if (sent == 0) "Новых событий для отправки нет" else "ПК подтвердил событий: $sent"
            }
        }
        message = label("", 16f)
        label("Ручная настройка сервера (USB или HTTPS)", 18f)
        address = EditText(this).apply {
            isSingleLine = true
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_URI
            hint = "http://127.0.0.1:8000"
            setText(prefs.getString("endpoint", ""))
            column.addView(this)
        }
        button("Сохранить адрес") {
            try {
                val base = address.text.toString().let { if (it.isBlank()) "" else Upload.endpoint(it) }
                Upload.schedule(this, base.isNotBlank())
                prefs.edit().putString("endpoint", base).remove("upload").apply()
                message.text = if (base.isBlank()) "Обмен выключен" else "Адрес сохранён"
            } catch (e: Exception) { message.text = e.localizedMessage }
        }
        button("Отправить по сохранённому адресу") {
            val base = prefs.getString("endpoint", "").orEmpty()
            if (base.isBlank()) message.text = "Сначала сохраните адрес сервера"
            else runIO { "Подтверждено событий: " + Upload.send(this, base) }
        }
    }

    private fun runIO(action: () -> String) {
        sync.isEnabled = false
        io.execute {
            val result = try { action() } catch (e: Exception) { "Операция прервана: " + e.localizedMessage }
            runOnUiThread { if (!isDestroyed) { message.text = result; sync.isEnabled = true } }
        }
    }

    @Deprecated("Platform document picker callback")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == 1 && resultCode == RESULT_OK) data?.data?.let { uri ->
            runIO {
                val stream = requireNotNull(contentResolver.openOutputStream(uri, "wt"))
                "Экспортировано событий: " + Journal.get(this).export(stream)
            }
        }
    }
    override fun onResume() { super.onResume(); handler.post(refresh) }
    override fun onPause() { handler.removeCallbacks(refresh); super.onPause() }
    override fun onDestroy() { io.shutdown(); super.onDestroy() }
}
