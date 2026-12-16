# PLAYLIST_NAME_OVERRIDES: {playlist ID: name} replaces the name Spotify reports for that playlist.
# Real case (12/15): Spotify's AI DJ playlist has no name, so its song lines read
# "[spotify:playlist:37i9dQZF1EYkqdzj48dyYq]" on screen and in the ntfy

import time as real_time

import pytest

import spotify_monitor as monitor
from playlist_harness import PlaylistSession, song
from test_listening_activity import feed_entity
from test_playlist_detection_scenarios import make_playlist

AI_DJ_ID = "37i9dQZF1EYkqdzj48dyYq"
AI_DJ_URI = f"spotify:playlist:{AI_DJ_ID}"
OVERRIDES = {AI_DJ_ID: "AI DJ Playlist", "dafsdfsfsdfsadfadsaW2Q23": "Made up name"}


@pytest.fixture(autouse=True)
def fresh_warning(monkeypatch):
    monkeypatch.setattr(monitor, "PLAYLIST_NAME_OVERRIDES_INVALID_WARNED", False)


# The key may be the bare ID, the URI or a share URL (with or without its ?si= part); only playlists match
@pytest.mark.parametrize("key", [AI_DJ_ID, AI_DJ_URI, f"https://open.spotify.com/playlist/{AI_DJ_ID}?si=abc123", f" {AI_DJ_ID} "])
def test_the_key_can_be_an_id_uri_or_url(monkeypatch, key):
    monkeypatch.setattr(monitor, "PLAYLIST_NAME_OVERRIDES", {key: " AI DJ Playlist "})
    assert monitor.playlist_name_override(AI_DJ_URI) == "AI DJ Playlist"
    assert monitor.playlist_name_override("spotify:playlist:somethingElse0000000000") is None
    assert monitor.playlist_name_override(f"spotify:album:{AI_DJ_ID}") is None
    assert monitor.playlist_name_override(None) is None


def test_several_overrides_each_match_their_own_playlist(monkeypatch):
    monkeypatch.setattr(monitor, "PLAYLIST_NAME_OVERRIDES", OVERRIDES)
    assert monitor.playlist_name_override(AI_DJ_URI) == "AI DJ Playlist"
    assert monitor.playlist_name_override("spotify:playlist:dafsdfsfsdfsadfadsaW2Q23") == "Made up name"


# A malformed setting is ignored with one warning, instead of stopping the monitor
@pytest.mark.parametrize("value", [[(AI_DJ_ID, "AI DJ Playlist")], {AI_DJ_ID: 5}, {AI_DJ_ID: ""}])
def test_a_malformed_setting_is_ignored_with_one_warning(monkeypatch, capsys, value):
    monkeypatch.setattr(monitor, "PLAYLIST_NAME_OVERRIDES", value)
    assert monitor.playlist_name_override(AI_DJ_URI) is None
    assert monitor.playlist_name_override(AI_DJ_URI) is None
    assert capsys.readouterr().out.count("PLAYLIST_NAME_OVERRIDES") == 1


# The live listening-activity backend uses the override and skips the name lookup it replaces
def test_live_backend_uses_the_override(monkeypatch):
    monkeypatch.setattr(monitor, "PLAYLIST_NAME_OVERRIDES", OVERRIDES)
    lookups = []
    monkeypatch.setattr(monitor, "spotify_activity_metadata", lambda kind, uri, token: "Friend" if kind == "user" else lookups.append(uri))
    entity = feed_entity()
    entity["followEntity"]["activity"]["contextUri"] = AI_DJ_URI
    _, info = monitor.spotify_get_friend_info(monitor.spotify_normalize_listening_activity({"entities": [entity]}), "watched-user")
    track = {"sp_track_name": "Track", "sp_artist_name": "Artist", "sp_artist_uri": "spotify:artist:a", "sp_album_name": "Album", "sp_album_uri": "spotify:album:a"}
    monitor.spotify_complete_live_activity(info, "token", track)
    assert info["sp_playlist"] == "AI DJ Playlist"
    assert lookups == []


# Without an override the live backend still looks the name up, falling back to the URI as before
def test_live_backend_without_an_override_is_unchanged(monkeypatch):
    monkeypatch.setattr(monitor, "PLAYLIST_NAME_OVERRIDES", {"otherPlaylist0000000000": "Other"})
    monkeypatch.setattr(monitor, "spotify_activity_metadata", lambda kind, uri, token: "Friend" if kind == "user" else None)
    entity = feed_entity()
    entity["followEntity"]["activity"]["contextUri"] = AI_DJ_URI
    _, info = monitor.spotify_get_friend_info(monitor.spotify_normalize_listening_activity({"entities": [entity]}), "watched-user")
    monitor.spotify_complete_live_activity(info, "token", {"sp_track_name": "Track", "sp_artist_name": "Artist", "sp_album_name": "Album", "sp_album_uri": "spotify:album:a"})
    assert info["sp_playlist"] == AI_DJ_URI


# Buddylist backend, through the monitoring loop: the song line shows the override
def test_buddylist_song_line_shows_the_override(monkeypatch):
    monkeypatch.setattr(monitor, "PLAYLIST_NAME_OVERRIDES", OVERRIDES)
    base = int(real_time.time())
    seq = [(song("Mr. Brightside", 0, AI_DJ_URI, AI_DJ_URI, base), base),
           (song("Birthday Sex", 220, AI_DJ_URI, AI_DJ_URI, base), base + 220)]
    # A monitored playlist the AI DJ songs aren't on, as the harness needs one
    session = PlaylistSession(monkeypatch, make_playlist(), seq, iterations=6)
    playlists = [record["playlist"] for record in session.song_records()]
    assert playlists and all(playlist == "AI DJ Playlist" for playlist in playlists), playlists


# The setting is accepted from a config file
def test_the_setting_loads_from_a_config_file():
    values = monitor.parse_config_content('PLAYLIST_NAME_OVERRIDES = {\n    "37i9dQZF1EYkqdzj48dyYq": "AI DJ Playlist",\n    "dafsdfsfsdfsadfadsaW2Q23": "Made up name",\n}\n')
    assert values["PLAYLIST_NAME_OVERRIDES"] == OVERRIDES
