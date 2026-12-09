package org.musicstats

import org.junit.Assert.*
import org.junit.Test

class PlaybackTest {
    private val first = Sample("a", "Трек", "Артист", 0, 100000, "PLAYING", 1000)
    private fun types(prev: Sample?, next: Sample?) = transition(prev, next, next?.at ?: 2000).edges.map { it.type }

    @Test fun startProgressPauseResume() {
        assertEquals(listOf("TRACK_STARTED"), types(null, first))
        assertEquals(emptyList<String>(), types(first, first.copy(position = 10000)))
        val paused = first.copy(state = "PAUSED")
        assertEquals(listOf("PLAYBACK_PAUSED"), types(first, paused))
        assertTrue(types(paused, paused).isEmpty())
        assertEquals(listOf("PLAYBACK_RESUMED"), types(paused, first))
        assertTrue(types(null, paused).isEmpty())
    }
    @Test fun switchEndAndStop() {
        val next = first.copy(id = "b", at = 2000)
        assertEquals(listOf("TRACK_CHANGED", "TRACK_STARTED"), types(first, next))
        assertEquals(listOf("TRACK_ENDED", "TRACK_STARTED"), types(first.copy(position = 99000), next))
        assertEquals(listOf("PLAYBACK_STOPPED"), types(first, null))
        assertTrue(types(null, null).isEmpty())
    }
    @Test fun unknownFieldsAndSeek() {
        val partial = first.copy(id = null, position = null, duration = null)
        assertTrue(types(partial, first).isEmpty())
        assertTrue(types(first.copy(position = 90000), first).isEmpty())
        assertNull(transition(partial, null, 4000).edges.single().sample.position)
    }
    @Test fun positionResetOnEndDoesNotHideTheEnd() {
        val nearEnd = first.copy(position = 98200)
        val reset = nearEnd.copy(position = 0, state = "PAUSED", at = 3000)
        val paused = transition(nearEnd, reset, reset.at)
        assertEquals(100000L, paused.next?.position)
        val next = first.copy(id = "b", at = 3050)
        assertEquals(listOf("TRACK_ENDED", "TRACK_STARTED"), types(paused.next, next))
    }
    @Test fun sameTrackWrapOpensANewListen() {
        val nearEnd = first.copy(position = 98300)
        val wrapped = first.copy(position = 700, at = 3400)
        val result = transition(nearEnd, wrapped, wrapped.at)
        assertEquals(listOf("TRACK_ENDED", "TRACK_STARTED"), result.edges.map { it.type })
        assertEquals(listOf(2700L, 2700L), result.edges.map { it.sample.at })
        assertEquals(wrapped, result.next)
        val afterLongGap = wrapped.copy(at = 20_000)
        assertTrue(types(nearEnd, afterLongGap).isEmpty())
    }
}
