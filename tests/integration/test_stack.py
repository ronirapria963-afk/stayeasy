"""End-to-end tests through nginx against the docker-compose.test.yml stack.

These prove what unit tests cannot: the nginx routes, the real HTTP call from
bookings-service to rooms-service, and the containers' configuration.
"""

import uuid

import requests


def test_ui_is_served(base_url):
    """nginx serves the StayEasy web UI at /."""
    response = requests.get(f"{base_url}/", timeout=5)
    assert response.status_code == 200
    assert "StayEasy" in response.text


def test_version_endpoint_reports_app_version(base_url):
    """/version.json reports the APP_VERSION passed to the frontend container."""
    assert requests.get(f"{base_url}/version.json", timeout=5).json() == {"version": "ci-integration"}


def test_health_covers_whole_chain(base_url):
    """/health through nginx runs the deep check: DynamoDB and rooms-service both OK."""
    body = requests.get(f"{base_url}/health", timeout=5).json()
    assert body == {"status": "ok", "checks": {"dynamodb": "ok", "rooms_service": "ok"}}


def test_room_crud(base_url):
    """Full room create, list, update and delete works through the nginx /api/rooms/ route."""
    rooms = f"{base_url}/api/rooms/"
    number = uuid.uuid4().hex[:6]  # unique, so the test can be re-run against the same stack

    created = requests.post(rooms, json={"number": number, "type": "suite", "price": 250}, timeout=5)
    assert created.status_code == 201
    room = created.json()

    assert any(r["room_id"] == room["room_id"] for r in requests.get(rooms, timeout=5).json())

    updated = requests.put(f"{rooms}{room['room_id']}", json={"status": "maintenance"}, timeout=5)
    assert updated.status_code == 200 and updated.json()["status"] == "maintenance"

    assert requests.delete(f"{rooms}{room['room_id']}", timeout=5).status_code == 204
    assert requests.get(f"{rooms}{room['room_id']}", timeout=5).status_code == 404


def test_room_validation_through_nginx(base_url):
    """Validation errors (400 with a JSON message) pass through nginx unchanged."""
    response = requests.post(f"{base_url}/api/rooms/", json={"number": "1"}, timeout=5)
    assert response.status_code == 400
    assert "Missing required field" in response.json()["error"]


def test_booking_crud_uses_rooms_service(base_url):
    """Booking CRUD works end to end, with a real HTTP room check and 409 on overlap."""
    room = requests.post(
        f"{base_url}/api/rooms/", json={"number": uuid.uuid4().hex[:6], "type": "double", "price": 99}, timeout=5
    ).json()
    bookings = f"{base_url}/api/bookings/"

    created = requests.post(
        bookings,
        json={"room_id": room["room_id"], "guest_name": "Integration Guest", "check_in": "2027-08-01", "check_out": "2027-08-03"},
        timeout=5,
    )
    assert created.status_code == 201, created.text
    booking = created.json()

    assert requests.get(f"{bookings}{booking['booking_id']}", timeout=5).json()["guest_name"] == "Integration Guest"

    moved = requests.put(f"{bookings}{booking['booking_id']}", json={"check_out": "2027-08-05"}, timeout=5)
    assert moved.status_code == 200 and moved.json()["check_out"] == "2027-08-05"

    clash = requests.post(
        bookings,
        json={"room_id": room["room_id"], "guest_name": "Second", "check_in": "2027-08-04", "check_out": "2027-08-06"},
        timeout=5,
    )
    assert clash.status_code == 409

    assert requests.delete(f"{bookings}{booking['booking_id']}", timeout=5).status_code == 204
    requests.delete(f"{base_url}/api/rooms/{room['room_id']}", timeout=5)


def test_booking_for_missing_room_is_rejected(base_url):
    """A booking for a room that does not exist is rejected with 400 across the real network."""
    response = requests.post(
        f"{base_url}/api/bookings/",
        json={"room_id": "no-such-room", "guest_name": "Nobody", "check_in": "2027-01-01", "check_out": "2027-01-02"},
        timeout=5,
    )
    assert response.status_code == 400
    assert "does not exist" in response.json()["error"]


def test_unknown_api_path_returns_json_404(base_url):
    """An unknown room id through nginx returns the service's JSON 404."""
    response = requests.get(f"{base_url}/api/rooms/{uuid.uuid4()}", timeout=5)
    assert response.status_code == 404
    assert "not found" in response.json()["error"].lower()
