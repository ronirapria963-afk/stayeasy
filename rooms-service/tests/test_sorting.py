"""Tests for natural room-number sorting.

WHY a separate file: room numbers are text ("101", "9", "12B"), and plain text
sorting would put "10" before "9", which looks wrong to hotel staff in the UI.
"""

import app as rooms_app


def test_numeric_rooms_sort_naturally(client, make_room):
    """Room 9 is listed before room 10 (text sorting would reverse them)."""
    for number in ("10", "9", "100"):
        make_room(number=number)
    assert [r["number"] for r in client.get("/rooms").get_json()] == ["9", "10", "100"]


def test_sort_key_handles_suffixes_and_non_numeric():
    """Suffixed numbers follow their base number; names without digits go last."""
    rooms = [{"number": n} for n in ("Annex", "101A", "101", "2")]
    assert [r["number"] for r in sorted(rooms, key=rooms_app.room_sort_key)] == ["2", "101", "101A", "Annex"]
