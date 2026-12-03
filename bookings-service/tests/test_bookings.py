"""Unit tests for bookings-service.

Covers CRUD, validation, the call to rooms-service, double-booking
protection, the deep health check (including BREAK_HEALTH) and logging.
"""

import json

import pytest
from botocore.exceptions import ClientError

import app as bookings_app


def booking_body(**overrides):
    """Return a valid booking payload; keyword overrides change individual fields."""
    body = {"room_id": "room-1", "guest_name": "Ada", "check_in": "2027-03-01", "check_out": "2027-03-04"}
    body.update(overrides)
    return body


# ---------- health ----------

def test_health_returns_ok(client):
    """Shallow /health returns 200 and the service name (used by the container HEALTHCHECK)."""
    assert client.get("/health").get_json() == {"status": "ok", "service": "bookings-service"}


def test_deep_health_ok_when_dynamodb_and_rooms_are_up(client, rooms):
    """Deep health is 200 only when DynamoDB and rooms-service /health are both OK."""
    response = client.get("/health/deep")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok", "checks": {"dynamodb": "ok", "rooms_service": "ok"}}
    assert rooms.calls[-1] == "http://rooms.test:5000/health"


def test_deep_health_503_when_rooms_down(client, rooms):
    """Deep health returns 503 when rooms-service cannot be reached."""
    rooms.down = True
    response = client.get("/health/deep")
    assert response.status_code == 503
    assert response.get_json()["checks"]["rooms_service"] == "error: ConnectionError"


def test_deep_health_503_when_rooms_unhealthy(client, rooms):
    """Deep health returns 503 when rooms-service answers with an error status."""
    rooms.status_override = 500
    response = client.get("/health/deep")
    assert response.status_code == 503
    assert response.get_json()["checks"]["rooms_service"] == "status 500"


def test_deep_health_503_when_table_missing(client, table):
    """Deep health returns 503 when the DynamoDB table is unreachable (deleted)."""
    table.delete()
    response = client.get("/health/deep")
    assert response.status_code == 503
    assert response.get_json()["checks"]["dynamodb"].startswith("error")


def test_break_health_forces_500(client, monkeypatch):
    """BREAK_HEALTH=true is how the failed-deploy demo produces an unhealthy release."""
    monkeypatch.setenv("BREAK_HEALTH", "true")
    response = client.get("/health/deep")
    assert response.status_code == 500
    assert response.get_json()["status"] == "broken"


def test_break_health_false_is_ignored(client, monkeypatch):
    """Only BREAK_HEALTH=true breaks health; any other value leaves it healthy."""
    monkeypatch.setenv("BREAK_HEALTH", "false")
    assert client.get("/health/deep").status_code == 200


# ---------- create ----------

def test_create_booking(client, table):
    """Creating a booking returns 201 with an id and timestamp, and stores it in DynamoDB."""
    response = client.post("/bookings", json=booking_body())
    assert response.status_code == 201
    body = response.get_json()
    assert body["booking_id"] and body["created_at"]
    assert body["guest_name"] == "Ada"
    assert table.get_item(Key={"booking_id": body["booking_id"]})["Item"]["room_id"] == "room-1"


def test_create_booking_trims_guest_name(client):
    """Leading and trailing spaces are trimmed from the guest name."""
    body = client.post("/bookings", json=booking_body(guest_name="  Grace  ")).get_json()
    assert body["guest_name"] == "Grace"


def test_create_booking_for_missing_room_is_rejected(client, table):
    """A booking for a room that rooms-service does not know is rejected with 400 and not stored."""
    response = client.post("/bookings", json=booking_body(room_id="ghost"))
    assert response.status_code == 400
    assert "does not exist" in response.get_json()["error"]
    assert table.scan()["Items"] == []  # nothing stored


def test_create_booking_when_rooms_service_down_returns_503(client, rooms):
    """If rooms-service is unreachable, creating a booking returns a clean 503."""
    rooms.down = True
    response = client.post("/bookings", json=booking_body())
    assert response.status_code == 503
    assert response.get_json() == {"error": "Rooms service unavailable, please retry"}


def test_create_booking_when_rooms_service_errors_returns_503(client, rooms):
    """If rooms-service answers with a 5xx error, creating a booking returns 503."""
    rooms.status_override = 502
    assert client.post("/bookings", json=booking_body()).status_code == 503


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"room_id": ""}, "Missing required field(s): room_id"),
        ({"guest_name": None}, "Missing required field(s): guest_name"),
        ({"guest_name": "   "}, "'guest_name' must be"),
        ({"guest_name": "x" * 101}, "'guest_name' must be"),
        ({"check_in": "01/03/2027"}, "'check_in' must be a date"),
        ({"check_out": 20270301}, "'check_out' must be a date"),
        ({"check_out": "2027-03-01"}, "'check_out' must be after 'check_in'"),
        ({"check_out": "2027-02-01"}, "'check_out' must be after 'check_in'"),
        ({"check_out": "2028-03-02"}, "cannot be longer than 365 nights"),
    ],
)
def test_create_booking_validation(client, overrides, message):
    """Each invalid field or date combination is rejected with 400 and a clear message."""
    response = client.post("/bookings", json=booking_body(**overrides))
    assert response.status_code == 400
    assert message in response.get_json()["error"]


def test_create_booking_rejects_non_object(client):
    """A body that is not a JSON object is rejected with 400."""
    assert client.post("/bookings", data="nope", content_type="application/json").status_code == 400


def test_overlapping_booking_is_rejected(client, make_booking):
    """Overlapping stays in the same room are rejected with 409 (no double-booking)."""
    make_booking(check_in="2027-05-10", check_out="2027-05-15")
    response = client.post("/bookings", json=booking_body(check_in="2027-05-14", check_out="2027-05-16"))
    assert response.status_code == 409
    assert "already booked" in response.get_json()["error"]


def test_back_to_back_bookings_are_allowed(client, make_booking):
    """Checking out on the day the next guest checks in is not an overlap."""
    make_booking(check_in="2027-05-10", check_out="2027-05-15")
    make_booking(check_in="2027-05-15", check_out="2027-05-16")


def test_same_dates_different_room_allowed(client, make_booking):
    """The same dates in different rooms do not conflict."""
    make_booking(room_id="room-1")
    make_booking(room_id="room-2")


# ---------- read ----------

def test_list_bookings_newest_check_in_first(client, make_booking):
    """Bookings are listed newest check-in first, and /bookings/ with a trailing slash works."""
    make_booking(check_in="2027-01-01", check_out="2027-01-02")
    make_booking(check_in="2027-06-01", check_out="2027-06-02")
    dates = [b["check_in"] for b in client.get("/bookings/").get_json()]
    assert dates == ["2027-06-01", "2027-01-01"]


def test_list_bookings_follows_pagination(rooms, monkeypatch):
    """Scan results larger than 1 MB come in pages; all pages must be returned."""
    pages = [
        {"Items": [{"booking_id": "a", "check_in": "2027-01-01"}], "LastEvaluatedKey": {"booking_id": "a"}},
        {"Items": [{"booking_id": "b", "check_in": "2027-02-01"}]},
    ]
    calls = []

    class FakeTable:
        def scan(self, **kwargs):
            calls.append(kwargs)
            return pages[len(calls) - 1]

    fake_resource = type("R", (), {"Table": lambda self, name: FakeTable()})()
    monkeypatch.setattr(bookings_app.boto3, "resource", lambda *a, **k: fake_resource)
    body = bookings_app.create_app().test_client().get("/bookings").get_json()
    assert [b["booking_id"] for b in body] == ["b", "a"]
    assert calls[1] == {"ExclusiveStartKey": {"booking_id": "a"}}


def test_get_booking(client, make_booking):
    """Fetching a booking by id returns exactly the booking that was created."""
    booking = make_booking()
    assert client.get(f"/bookings/{booking['booking_id']}").get_json() == booking


def test_get_missing_booking_404(client):
    """Fetching an unknown booking id returns 404."""
    assert client.get("/bookings/nope").status_code == 404


# ---------- update ----------

def test_update_booking_dates(client, make_booking):
    """PUT changes only the dates sent and keeps the other fields, including created_at."""
    booking = make_booking(check_in="2027-01-10", check_out="2027-01-12")
    response = client.put(f"/bookings/{booking['booking_id']}", json={"check_out": "2027-01-14"})
    assert response.status_code == 200
    body = response.get_json()
    assert body["check_out"] == "2027-01-14"
    assert body["check_in"] == "2027-01-10"
    assert body["created_at"] == booking["created_at"]


def test_update_booking_does_not_conflict_with_itself(client, make_booking):
    """Moving a booking's own dates is not treated as an overlap with itself."""
    booking = make_booking(check_in="2027-01-10", check_out="2027-01-12")
    response = client.put(f"/bookings/{booking['booking_id']}", json={"check_in": "2027-01-11"})
    assert response.status_code == 200


def test_update_booking_invalid_dates(client, make_booking):
    """An update that puts check_in after check_out is rejected with 400."""
    booking = make_booking(check_in="2027-01-10", check_out="2027-01-12")
    response = client.put(f"/bookings/{booking['booking_id']}", json={"check_in": "2027-01-20"})
    assert response.status_code == 400


def test_update_booking_to_missing_room(client, make_booking):
    """Moving a booking to a room that does not exist is rejected with 400."""
    booking = make_booking()
    response = client.put(f"/bookings/{booking['booking_id']}", json={"room_id": "ghost"})
    assert response.status_code == 400
    assert "does not exist" in response.get_json()["error"]


def test_update_booking_to_other_room(client, make_booking):
    """A booking can be moved to another existing room."""
    booking = make_booking()
    response = client.put(f"/bookings/{booking['booking_id']}", json={"room_id": "room-2"})
    assert response.status_code == 200
    assert response.get_json()["room_id"] == "room-2"


def test_update_booking_overlap(client, make_booking):
    """An update that would overlap another booking in the same room is rejected with 409."""
    make_booking(check_in="2027-01-10", check_out="2027-01-12")
    other = make_booking(check_in="2027-01-20", check_out="2027-01-22")
    response = client.put(f"/bookings/{other['booking_id']}", json={"check_in": "2027-01-11"})
    assert response.status_code == 409


def test_update_booking_nothing_to_update(client, make_booking):
    """Read-only fields (booking_id) are ignored, so the PUT is rejected with 400 'Nothing to update'."""
    booking = make_booking()
    response = client.put(f"/bookings/{booking['booking_id']}", json={"booking_id": "hijack"})
    assert response.status_code == 400
    assert "Nothing to update" in response.get_json()["error"]


def test_update_booking_non_object(client, make_booking):
    """An update body that is not a JSON object is rejected with 400."""
    booking = make_booking()
    assert client.put(f"/bookings/{booking['booking_id']}", json=["x"]).status_code == 400


def test_update_missing_booking_404(client):
    """Updating an unknown booking id returns 404."""
    assert client.put("/bookings/nope", json={"guest_name": "X"}).status_code == 404


# ---------- delete ----------

def test_delete_booking(client, make_booking):
    """Deleting a booking returns 204 and the booking is gone afterwards (404)."""
    booking = make_booking()
    assert client.delete(f"/bookings/{booking['booking_id']}").status_code == 204
    assert client.get(f"/bookings/{booking['booking_id']}").status_code == 404


def test_delete_missing_booking_404(client):
    """Deleting an unknown booking id returns 404."""
    assert client.delete("/bookings/nope").status_code == 404


def test_delete_unexpected_error_503(client, monkeypatch):
    """An unexpected DynamoDB error on delete is reported as 503, not a stack trace."""
    error = ClientError({"Error": {"Code": "InternalServerError", "Message": "x"}}, "DeleteItem")

    def boom(*_args, **_kwargs):
        raise error

    monkeypatch.setattr("botocore.client.BaseClient._make_api_call", boom)
    assert client.delete("/bookings/some-id").status_code == 503


# ---------- errors and logging ----------

def test_unknown_route_404_json(client):
    """Unknown URLs return a JSON 404 body, not Flask's default HTML page."""
    assert client.get("/nowhere").get_json() == {"error": "Not found"}


def test_wrong_method_405_json(client):
    """An unsupported HTTP method returns 405."""
    assert client.patch("/bookings").status_code == 405


def test_database_error_returns_503(client, monkeypatch):
    """When DynamoDB fails, clients get a clean 503 instead of a stack trace."""
    def boom(*_args, **_kwargs):
        raise ClientError({"Error": {"Code": "ResourceNotFoundException", "Message": "gone"}}, "Scan")

    monkeypatch.setattr("botocore.client.BaseClient._make_api_call", boom)
    assert client.get("/bookings").status_code == 503


def test_requests_are_logged_as_json(client, capsys):
    """Each request writes one JSON log line with the fields CloudWatch Logs searches rely on."""
    client.get("/bookings")
    entry = json.loads([l for l in capsys.readouterr().out.splitlines() if l.strip()][-1])
    assert entry["service"] == "bookings-service"
    assert (entry["method"], entry["path"], entry["status"]) == ("GET", "/bookings", 200)
    assert {"timestamp", "level", "duration_ms"} <= entry.keys()
