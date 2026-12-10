"""Numbers are estimates from observed transitions, grouped by the local start of a listen."""
from collections import Counter, defaultdict
from datetime import timedelta
import re


ARTIST_SEPARATOR = re.compile(r"[,;]|\s+(?:feat(?:uring)?|ft)\.?\s+", re.IGNORECASE)


def track_key(title, artist):
    credits = {part.strip().casefold() for part in ARTIST_SEPARATOR.split(artist or "") if part.strip()}
    return (title or "").strip().casefold(), frozenset(credits)


def artist_detail(stats, artist):
    key = artist.strip().casefold()
    entries = stats["artist_stats"]
    for entry in entries:
        if entry["artist"].casefold() == key:
            rank = 1 + sum(other["listened_ms"] > entry["listened_ms"] for other in entries)
            return {**entry, "rank": rank}
    return {"artist": artist.strip(), "count": 0, "listened_ms": 0, "rank": None}


def statistics(rows, now, zone, period, *, only_track=None):
    today = now.astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    start = {"all": None, "day": today, "week": today - timedelta(days=today.weekday()),
             "month": today.replace(day=1), "year": today.replace(month=1, day=1)}[period]
    active = {}
    seen_tracks, seen_artists = set(), set()
    new_tracks, new_artists = [], []
    tracks, artists, calendar = Counter(), Counter(), Counter()
    artist_names = {}
    artist_times = Counter()
    months = defaultdict(Counter)
    hours, weekdays = [0] * 24, [0] * 7
    devices = Counter()
    totals = dict(started=0, listens=0, complete=0, skips=0, repeats=0, listened_ms=0, open=0)
    skip_positions = []
    heard = set()

    def finish(play, terminal=None):
        first = play["event"]
        if only_track is not None and track_key(first.get("title"), first.get("artist")) != only_track:
            return
        local = first["occurred_at"].astimezone(zone)
        if start is not None and local < start:
            return
        title = first.get("title") or first.get("track_id") or "Без названия"
        artist = first.get("artist")
        track = (artist or "", title)
        elapsed = play["ms"]
        totals["started"] += 1
        totals["listened_ms"] += elapsed
        if elapsed:
            for name in play["artists"]:
                artist_times[name] += elapsed
        duration = play["duration"]
        if terminal is not None and duration and elapsed >= .9 * duration:
            totals["complete"] += 1
        if terminal and terminal["event_type"] == "TRACK_CHANGED" and elapsed < 30000:
            totals["skips"] += 1
            if len(skip_positions) == 30:
                skip_positions.pop(0)
            skip_positions.append(dict(title=title, artist=artist, position_ms=terminal.get("position_ms")))
        if elapsed < 30000:
            return
        totals["listens"] += 1
        totals["repeats"] += int(track in heard)
        heard.add(track)
        tracks[track] += 1
        month = local.strftime("%Y-%m")
        for name in play["artists"]:
            artists[name] += 1
            months[month][name] += 1
        devices[first["device_id"]] += 1
        calendar[local.date().isoformat()] += 1
        hours[local.hour] += 1
        weekdays[local.weekday()] += 1

    for row in rows:
        at, kind, device = row["occurred_at"], row["event_type"], row["device_id"]
        if at > now:
            continue
        play = active.get(device)
        if kind == "TRACK_STARTED":
            if play:
                finish(play)
            title = row.get("title") or row.get("track_id")
            artist = row.get("artist")
            names = tuple(dict.fromkeys(
                artist_names.setdefault(name.casefold(), name)
                for part in ARTIST_SEPARATOR.split(artist or "")
                if (name := part.strip())
            ))
            active[device] = {"event": row, "since": at, "duration": row.get("duration_ms"),
                              "ms": 0, "artists": names}
            track = (artist or "", title)
            inside = start is None or at >= start
            if title and track not in seen_tracks:
                if inside:
                    new_tracks.append({"title": title, "artist": artist})
                seen_tracks.add(track)
            for name in names:
                if name not in seen_artists:
                    if inside:
                        new_artists.append(name)
                    seen_artists.add(name)
        elif play:
            if row.get("duration_ms"):
                play["duration"] = row["duration_ms"]
            if kind == "PLAYBACK_RESUMED":
                if play["since"] is None:
                    play["since"] = at
                continue
            if play["since"] is not None:
                play["ms"] += max(0, round((at - play["since"]).total_seconds() * 1000))
                play["since"] = None
            if kind != "PLAYBACK_PAUSED":
                finish(play, row)
                del active[device]
    for play in active.values():
        if start is None or play["event"]["occurred_at"] >= start:
            totals["open"] += 1
        finish(play)
    artist_stats = [
        dict(artist=name, count=artists[name], listened_ms=artist_times[name])
        for name in sorted(artist_times, key=lambda name: (-artists[name], -artist_times[name], name.casefold()))
    ]
    return dict(**totals, unique_tracks=len(tracks), unique_artists=len(artists),
                top_tracks=[dict(artist=a, title=t, count=n) for (a, t), n in tracks.most_common(30)],
                top_artists=[dict(artist=a, count=n) for a, n in artists.most_common(30)],
                artist_stats=artist_stats,
                new_tracks=new_tracks[-30:][::-1], new_artists=new_artists[-30:][::-1],
                new_track_count=len(new_tracks), new_artist_count=len(new_artists),
                hours=hours, weekdays=weekdays, calendar=dict(sorted(calendar.items())),
                months={m: c.most_common(1)[0][0] for m, c in sorted(months.items())},
                devices=devices, skip_positions=skip_positions[::-1])
