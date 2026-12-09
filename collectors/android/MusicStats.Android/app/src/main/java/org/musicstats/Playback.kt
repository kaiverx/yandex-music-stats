package org.musicstats

/** Snapshot of one observation. Position and duration may be unknown. */
data class Sample(val id: String?, val title: String?, val artist: String?,
                  val position: Long?, val duration: Long?, val state: String, val at: Long) {
    fun sameTrack(other: Sample): Boolean =
        if (id != null && other.id != null) id == other.id
        else title != null && title == other.title && artist == other.artist

    fun atTime(time: Long): Sample {
        val elapsed = if (state == "PLAYING") (time - at).coerceIn(0, 10_000) else 0
        return copy(position = position?.let { (it + elapsed).coerceAtMost(duration ?: Long.MAX_VALUE) }, at = time)
    }
}

data class Edge(val type: String, val sample: Sample)
data class Transition(val next: Sample?, val edges: List<Edge>)

private fun Sample.nearEnd(): Boolean =
    duration != null && position != null && duration >= 5_000 && position >= duration - 1_500

/** TRACK_CHANGED closes the outgoing track. Only TRACK_STARTED opens a listen. */
fun transition(previous: Sample?, observed: Sample?, time: Long): Transition {
    val edges = mutableListOf<Edge>()
    val active = observed?.takeUnless { it.state == "STOPPED" }
    val current = if (previous != null && active != null && previous.sameTrack(active) &&
        previous.state == "PLAYING" && active.state == "PAUSED" && active.position == 0L &&
        time - previous.at in 0..6_000 && previous.atTime(time).nearEnd()
    ) active.copy(position = previous.atTime(time).position) else active

    // The player can loop without changing its media ID. Require an end-to-start jump.
    if (previous != null && current != null && previous.sameTrack(current) &&
        current.state == "PLAYING" && current.position != null && current.position in 0..2_000 &&
        time - previous.at in 0..6_000 && (previous.nearEnd() ||
            (previous.state == "PLAYING" && previous.atTime(time - current.position).nearEnd()))
    ) {
        val boundary = (time - current.position).coerceAtLeast(previous.at)
        val end = previous.copy(position = previous.duration, state = "STOPPED", at = boundary)
        val start = current.copy(position = 0, at = boundary)
        return Transition(current, listOf(Edge("TRACK_ENDED", end), Edge("TRACK_STARTED", start)))
    }

    if (previous != null && (current == null || !previous.sameTrack(current))) {
        val outgoing = if (observed != null && previous.sameTrack(observed) && observed.position != null && observed.position > 0)
            previous.copy(position = observed.position, at = time) else previous.atTime(if (time - previous.at > 15_000) previous.at else time)
        val type = when {
            outgoing.nearEnd() -> "TRACK_ENDED"
            current != null -> "TRACK_CHANGED"
            else -> "PLAYBACK_STOPPED"
        }
        edges += Edge(type, outgoing.copy(state = "STOPPED"))
    }
    if (current == null) return Transition(null, edges)
    if (previous == null || !previous.sameTrack(current)) {
        if (current.state != "PLAYING") return Transition(null, edges)
        edges += Edge("TRACK_STARTED", current)
    } else if (previous.state != current.state) {
        edges += Edge(if (current.state == "PLAYING") "PLAYBACK_RESUMED" else "PLAYBACK_PAUSED", current)
    }
    return Transition(current, edges)
}
