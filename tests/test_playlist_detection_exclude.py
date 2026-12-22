# PLAYLIST_DETECTION_EXCLUDE: while a listed playlist is playing, no monitored playlist is counted or detected.
# Real case (12/21 JMK): Spotify's AI DJ picks songs from anywhere, many of them also on Liked Songs and
# Discovery Zone, so a DJ session showed both as Detected, tagged songs with them and marked others "*"

import time as real_time

import pytest

import spotify_monitor as monitor
from playlist_harness import PlaylistSession, song
from test_playlist_detection_scenarios import make_playlist

AI_DJ_ID = "37i9dQZF1EYkqdzj48dyYq"
AI_DJ_URI = f"spotify:playlist:{AI_DJ_ID}"
OTHER_URI = "spotify:playlist:6yvI7zRuB5uw7Kniv76qdr"


@pytest.fixture(autouse=True)
def ai_dj_excluded(monkeypatch):
    monkeypatch.setattr(monitor, "PLAYLIST_DETECTION_EXCLUDE", [AI_DJ_ID])
    monkeypatch.setattr(monitor, "PLAYLIST_DETECTION_EXCLUDE_INVALID_WARNED", False)
    monkeypatch.setattr(monitor, "PLAYLIST_NAME_OVERRIDES", {AI_DJ_ID: "AI DJ Playlist"})


# Songs three minutes apart, each a (track, "dj" or "other") pair
def session_of(monkeypatch, songs, **playlist):
    base = int(real_time.time())
    contexts = {"dj": (AI_DJ_URI, AI_DJ_URI), "other": ("Road Trip", OTHER_URI)}
    seq = [(song(track, 180 * n, *contexts[source], base), base + 180 * n) for n, (track, source) in enumerate(songs)]
    return PlaylistSession(monkeypatch, make_playlist(**playlist), seq, iterations=len(songs) + 4, inactivity_check_seconds=600)


def tags(session):
    return [(record["playlist"], record["icon_add"]) for record in session.song_records()]


# The 12/21 case: every song is on the monitored playlist, or tolerated by it, yet only the DJ is shown
DJ_SONGS = [("SONGA", "dj"), ("SONGB", "dj"), ("SONGA", "dj"), ("OFFLIST1", "dj"), ("SONGB", "dj")]


def test_songs_played_by_an_excluded_playlist_never_detect_another(monkeypatch):
    session = session_of(monkeypatch, DJ_SONGS)
    assert tags(session) == [("AI DJ Playlist", False)] * 5
    assert session.detected_offsets() == session.cleared_offsets() == []
    assert session.notifications_of_type("detected") == []


# The same songs without the setting, so the test above is known to cover the reported problem
def test_the_same_songs_are_detected_without_the_setting(monkeypatch):
    monkeypatch.setattr(monitor, "PLAYLIST_DETECTION_EXCLUDE", [])
    session = session_of(monkeypatch, DJ_SONGS)
    assert session.detected_offsets() == [6]
    assert ("Test Playlist", True) in tags(session)


# 'override' detects a playlist on the first song after a restart, which must not happen on the DJ either
def test_override_does_not_detect_on_an_excluded_first_song(monkeypatch):
    session = session_of(monkeypatch, [("SONGA", "dj"), ("SONGB", "dj")], override=True)
    assert tags(session) == [("AI DJ Playlist", False)] * 2
    assert session.detected_offsets() == []


# Going from a detected playlist to the DJ clears it on the DJ's first song, once, rather than after qty_end
# songs - whether or not that song is on it
@pytest.mark.parametrize("first_dj_song", ["SONGB", "OFFLIST1"])
def test_a_detected_playlist_is_cleared_when_the_excluded_one_starts(monkeypatch, first_dj_song):
    session = session_of(monkeypatch, [("SONGA", "other"), ("SONGB", "other"), ("SONGA", "other"), (first_dj_song, "dj"), ("SONGA", "dj")])
    assert session.detected_offsets() == [6]
    assert session.cleared_offsets() == [9]
    assert len(session.notifications_of_type("cleared")) == 1
    assert tags(session)[-2:] == [("AI DJ Playlist", False)] * 2


# Songs counted before or during the DJ don't carry over: the playlist needs its full qty_start afterwards
def test_counting_starts_from_zero_after_the_excluded_playlist(monkeypatch):
    session = session_of(monkeypatch, [("SONGA", "other"), ("SONGB", "other"), ("SONGA", "dj"), ("SONGB", "other"), ("SONGA", "other"), ("SONGB", "other")])
    assert session.detected_offsets() == [15]
    assert session.cleared_offsets() == []


# A playlist still detected when the friend went offline is cleared by a comeback on the DJ, after the Start banner
def test_a_comeback_on_the_excluded_playlist_clears_the_last_sessions_one(monkeypatch):
    base = int(real_time.time())
    other, dj = ("Road Trip", OTHER_URI), (AI_DJ_URI, AI_DJ_URI)
    seq = [
        (song("SONGA", 0, *other, base), base),
        (song("SONGB", 20, *other, base), base + 20),
        (song("SONGA", 40, *other, base), base + 40),
        (song("SONGA", 40, *other, base), base + 140),  # idle -> END
        (song("SONGB", 700, *dj, base), base + 700),
        (song("SONGA", 720, *dj, base), base + 720),
    ]
    session = PlaylistSession(monkeypatch, make_playlist(), seq, iterations=12)
    assert len(session.detected_offsets()) == 1
    assert session.cleared_offsets() == [0]
    assert session.output.rindex("Start notification sent") < session.output.index("' Cleared")
    assert tags(session)[-2:] == [("AI DJ Playlist", False)] * 2


# Its songs aren't looked up in it: nothing uses the answer, and the DJ has no track list to find them in
def test_an_excluded_playlists_songs_are_not_looked_up(monkeypatch):
    lookups = []
    monkeypatch.setattr(monitor, "compute_has_track", lambda token, playlist, *rest: lookups.append(playlist) or False)
    session = session_of(monkeypatch, [("SONGA", "dj"), ("OFFLIST1", "dj"), ("OFFLIST2", "other"), ("OFFLIST1", "dj")])
    assert lookups == ["Road Trip"]
    assert session.log_output.count("NOT FOUND in playlist") == 1


# Entries may be the bare ID, the URI or a share URL, and only a playlist context can match
@pytest.mark.parametrize("entry", [AI_DJ_ID, AI_DJ_URI, f"https://open.spotify.com/playlist/{AI_DJ_ID}?si=abc123", f" {AI_DJ_ID} "])
def test_an_entry_can_be_an_id_uri_or_url(monkeypatch, entry):
    monkeypatch.setattr(monitor, "PLAYLIST_DETECTION_EXCLUDE", ["somethingElse0000000000", entry])
    assert monitor.playlist_detection_excluded(AI_DJ_URI) is True
    assert monitor.playlist_detection_excluded(OTHER_URI) is False
    assert monitor.playlist_detection_excluded(f"spotify:album:{AI_DJ_ID}") is False
    assert monitor.playlist_detection_excluded(None) is False


# A malformed value is ignored with one warning, while the valid entries beside it still apply
@pytest.mark.parametrize("value,expected", [(AI_DJ_ID, False), ([5], False), (["", AI_DJ_ID], True), ({AI_DJ_ID: "AI DJ"}, False), (5, False)])
def test_a_malformed_value_is_ignored_with_one_warning(monkeypatch, capsys, value, expected):
    monkeypatch.setattr(monitor, "PLAYLIST_DETECTION_EXCLUDE", value)
    assert [monitor.playlist_detection_excluded(AI_DJ_URI) for _ in range(2)] == [expected] * 2
    assert capsys.readouterr().out.count("PLAYLIST_DETECTION_EXCLUDE") == 1


def test_the_setting_loads_from_a_config_file():
    values = monitor.parse_config_content(f'PLAYLIST_DETECTION_EXCLUDE = ["{AI_DJ_ID}"]\n')
    assert values["PLAYLIST_DETECTION_EXCLUDE"] == [AI_DJ_ID]
