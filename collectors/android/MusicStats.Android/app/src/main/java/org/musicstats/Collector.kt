package org.musicstats

import android.content.ComponentName
import android.media.MediaMetadata
import android.media.session.MediaController
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.service.notification.NotificationListenerService
import android.util.Log
import kotlin.math.roundToLong

class Collector : NotificationListenerService() {
    private val worker = HandlerThread("MusicStats sessions")
    private lateinit var handler: Handler
    private lateinit var manager: MediaSessionManager
    private val component by lazy { ComponentName(this, Collector::class.java) }
    private var controller: MediaController? = null
    private var callback: MediaController.Callback? = null
    private var connected = false
    private var pendingStop: Sample? = null
    private var stopObservedAt: Long? = null
    // Playback state and metadata often arrive in separate callbacks for one track change.
    private val sampleAfterCallbacks = Runnable { sample() }
    private val confirmStop = Runnable {
        stopObservedAt?.let { record(pendingStop, it) }
        pendingStop = null
        stopObservedAt = null
    }
    private val sessions = MediaSessionManager.OnActiveSessionsChangedListener { select(it.orEmpty()) }
    private val tick = object : Runnable {
        override fun run() {
            if (!connected) return
            try { select(manager.getActiveSessions(component)) }
            catch (e: SecurityException) { status("Доступ к медиасессиям отозван") }
            handler.postDelayed(this, 5_000)
        }
    }

    override fun onCreate() {
        super.onCreate()
        worker.start()
        handler = Handler(worker.looper)
        manager = getSystemService(MediaSessionManager::class.java)
    }

    private fun status(text: String) {
        val prefs = getSharedPreferences("settings", MODE_PRIVATE)
        if (prefs.getString("listener", "") != text) prefs.edit().putString("listener", text).apply()
    }

    override fun onListenerConnected() {
        super.onListenerConnected()
        handler.post {
            if (!connected) {
                try {
                    manager.addOnActiveSessionsChangedListener(sessions, component, handler)
                    connected = true
                    tick.run()
                } catch (e: SecurityException) { status("Нет доступа к медиасессиям") }
            }
        }
    }

    private fun select(list: List<MediaController>) {
        if (!connected) return
        val candidates = list.filter { it.packageName == "ru.yandex.music" }
        val next = candidates.firstOrNull { it.playbackState?.state == PlaybackState.STATE_PLAYING } ?: candidates.firstOrNull()
        if (controller?.sessionToken != next?.sessionToken) {
            detach()
            controller = next
            if (next != null) {
                val cb = object : MediaController.Callback() {
                    private fun queueSample() {
                        if (controller !== next) return
                        handler.removeCallbacks(sampleAfterCallbacks)
                        handler.postDelayed(sampleAfterCallbacks, 150)
                    }
                    override fun onMetadataChanged(metadata: MediaMetadata?) { queueSample() }
                    override fun onPlaybackStateChanged(state: PlaybackState?) { queueSample() }
                    override fun onSessionDestroyed() {
                        if (controller === next) {
                            detach()
                            observe(null)
                        }
                    }
                }
                callback = cb
                next.registerCallback(cb, handler)
            }
        }
        if (next == null) {
            observe(null)
            status("Доступ активен · ожидаю Яндекс Музыку")
        } else sample()
    }

    private fun observe(sample: Sample?) {
        if (sample == null || sample.state == "STOPPED") {
            if (stopObservedAt == null) {
                pendingStop = sample
                stopObservedAt = sample?.at ?: System.currentTimeMillis()
                handler.postDelayed(confirmStop, 400)
            }
            return
        }
        handler.removeCallbacks(confirmStop)
        pendingStop = null
        stopObservedAt = null
        record(sample, sample.at)
    }

    private fun record(s: Sample?, at: Long) {
        try { Journal.get(this).observe(s, at) }
        catch (e: android.database.SQLException) {
            Log.e("MusicStats", "Journal write failed", e)
            status("Ошибка записи SQLite: " + e.localizedMessage)
            throw e
        }
    }

    private fun sample() {
        val c = controller ?: return
        val p = c.playbackState ?: return
        val state = when (p.state) {
            PlaybackState.STATE_PLAYING -> "PLAYING"
            PlaybackState.STATE_PAUSED, PlaybackState.STATE_BUFFERING, PlaybackState.STATE_CONNECTING -> "PAUSED"
            PlaybackState.STATE_STOPPED, PlaybackState.STATE_ERROR -> "STOPPED"
            else -> return
        }
        val m = c.metadata
        fun field(key: String) = m?.getText(key)?.toString()?.trim()?.takeIf { it.isNotEmpty() }
        val id = field(MediaMetadata.METADATA_KEY_MEDIA_ID)
        val title = field(MediaMetadata.METADATA_KEY_TITLE) ?: field(MediaMetadata.METADATA_KEY_DISPLAY_TITLE)
        val artist = field(MediaMetadata.METADATA_KEY_ARTIST) ?: field(MediaMetadata.METADATA_KEY_ALBUM_ARTIST)
        if (title == null && id == null) {
            if (state == "STOPPED") observe(null)
            status("Сессия найдена · ожидаю метаданные")
            return
        }
        val duration = m?.getLong(MediaMetadata.METADATA_KEY_DURATION)?.takeIf { it > 0 }
        val age = if (state == "PLAYING" && p.lastPositionUpdateTime > 0)
            (SystemClock.elapsedRealtime() - p.lastPositionUpdateTime).coerceAtLeast(0) else 0
        val pos = p.position.takeIf { it >= 0 }?.let {
            (it + age * p.playbackSpeed.toDouble()).roundToLong().coerceIn(0, duration ?: Long.MAX_VALUE)
        }
        observe(Sample(id, title, artist, pos, duration, state, System.currentTimeMillis()))
        status("Сессия найдена · " + (title ?: id))
    }

    private fun detach() {
        handler.removeCallbacks(sampleAfterCallbacks)
        callback?.let { controller?.unregisterCallback(it) }
        controller = null
        callback = null
    }
    private fun disconnect() {
        connected = false
        handler.removeCallbacks(tick)
        handler.removeCallbacks(confirmStop)
        pendingStop = null
        stopObservedAt = null
        manager.removeOnActiveSessionsChangedListener(sessions)
        detach()
        status("Служба отключена")
    }
    override fun onListenerDisconnected() {
        handler.post { disconnect() }
        requestRebind(component)
        super.onListenerDisconnected()
    }
    override fun onDestroy() {
        handler.post { disconnect(); worker.quitSafely() }
        super.onDestroy()
    }
}
