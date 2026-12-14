"""asset_engine/midi.py: a MIDI file to a Walzer song."""
import pytest

from asset_engine import midi
from midi_files import demo, notes, smf, track


def test_the_demo_becomes_three_tracks_with_held_notes_chords_and_drums():
    song = midi.to_song(demo())
    src = song["source"]
    assert (song["bpm"], song["bars"], song["tracks"]) == (90, 2, ["melody", "strings", "kit"])
    assert 'note("g4@4 a4@4 c5@12 d5@4 c5@8").slow(2).sound("grand")' in src  # c5 rings across the bar line
    assert 'note("[c3,e3,g3]@16 f3@16").slow(2).sound("warmPad")' in src
    assert 'sound("[bd,hh]@2 hh@2 [hh,sd]@2' in src
    assert "loop: false, tail: 4" in src and "loop: false" not in midi.to_song(demo(), loop=True)["source"]


def test_overlapping_notes_go_to_another_voice():
    q = 480
    src = midi.to_song(smf([track(notes(0, [(0, 4 * q, 60), (q, 2 * q, 64)]))]))["source"]
    assert 'stack(\n  note("c4@16").slow(1),\n  note("~@4 e4@4 ~@8").slow(1)\n)' in src


def test_triplets_get_a_grid_of_twelve():
    q = 480
    spans = [(i * q // 3, (i + 1) * q // 3, 60 + i % 3) for i in range(12)]
    assert "12 steps a bar" in midi.to_song(smf([track(notes(0, spans))]))["source"]


@pytest.mark.parametrize("data,said", [(b"nope", "not a MIDI file"), (smf([track([])]), "no notes"),
                                       (b"MThd" + bytes([0, 0, 0, 6, 0, 1, 0, 1, 0xE7, 0x28]), "SMPTE")])
def test_what_is_not_a_playable_file_is_said(data, said):
    with pytest.raises(midi.MidiError, match=said):
        midi.to_song(data)


def test_a_long_file_is_cut_at_the_longest_song_and_the_rest_is_counted():
    q = 480
    spans = [(i * q, (i + 1) * q, 60) for i in range(400)]  # 100 bars at 120 bpm is 200 s
    song = midi.to_song(smf([track(notes(0, spans))]))
    assert song["seconds"] <= midi.MAX_SECONDS and song["dropped"] > 0


def test_track_names_are_identifiers_and_never_collide():
    q = 480
    a, b = notes(0, [(0, q, 60)]), notes(1, [(0, q, 62)])
    src = midi.to_song(smf([track(a, "Song"), track(b, "1 lead"), track(notes(2, [(0, q, 64)]), "1 lead")]))["source"]
    assert "const song2 =" in src and "const t1lead =" in src and "const t1lead2 =" in src
