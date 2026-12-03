"""Unit tests for rooms-service.

Each test documents one rule of the API: happy-path CRUD, validation (400),
missing items (404) and how database failures are reported (503).
"""

import json
import logging

import pytest
from botocore.exceptions import ClientError

import app as rooms_app


# ---------- health ----------

def test_health_returns_ok(client):
    """Shallow /health returns 200 and the service name (used by the container HEALTHCHECK)."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok", "service": "rooms-service"}


# ---------- create ----------

def test_create_room_returns_201_with_generated_id(client):
    """Creating a room returns 201 with a generated room_id and the default status 'available'."""
    response = client.post("/rooms", json={"number": "101", "type": "single", "price": 80})
    assert response.status_code == 201
    body = response.get_json()
    assert body["room_id"]
    assert body["number"] == "101"
    assert body["type"] == "single"
    assert body["price"] == 80.0
    assert body["status"] == "available"  # default status


def test_create_room_rounds_price_to_cents(client):
    """Prices are rounded to whole cents (99.999 becomes 100.00)."""
    body = client.post("/rooms", json={"number": "1", "type": "suite", "price": "99.999"}).get_json()
    assert body["price"] == 100.0


def test_create_room_persists_to_dynamodb(client, table):
    """A created room is really written to the DynamoDB table, not just echoed back."""
    room = client.post("/rooms", json={"number": "7", "type": "double", "price": 50}).get_json()
    stored = table.get_item(Key={"room_id": room["room_id"]})["Item"]
    assert stored["number"] == "7"


def test_create_room_accepts_numeric_room_number(client):
    """A numeric room number is accepted and stored as a string."""
    body = client.post("/rooms", json={"number": 204, "type": "double", "price": 10}).get_json()
    assert body["number"] == "204"


@pytest.mark.parametrize(
    "payload, message",
    [
        ({"type": "single", "price": 10}, "Missing required field(s): number"),
        ({"number": "1", "price": 10}, "Missing required field(s): type"),
        ({"number": "1", "type": "single"}, "Missing required field(s): price"),
        ({"number": "", "type": "single", "price": 10}, "'number' must be"),
        ({"number": None, "type": "single", "price": 10}, "'number' must be"),
        ({"number": "12345678901", "type": "single", "price": 10}, "'number' must be"),
        ({"number": "1", "type": "penthouse", "price": 10}, "'type' must be one of"),
        ({"number": "1", "type": "single", "price": "cheap"}, "'price' must be a number"),
        ({"number": "1", "type": "single", "price": True}, "'price' must be a number"),
        ({"number": "1", "type": "single", "price": 0}, "'price' must be greater than 0"),
        ({"number": "1", "type": "single", "price": -5}, "'price' must be greater than 0"),
        ({"number": "1", "type": "single", "price": 1000000}, "'price' must be greater than 0"),
        ({"number": "1", "type": "single", "price": "NaN"}, "'price' must be greater than 0"),
        ({"number": "1", "type": "single", "price": 10, "status": "dirty"}, "'status' must be one of"),
    ],
)
def test_create_room_validation_errors(client, payload, message):
    """Each invalid payload is rejected with 400 and a clear, specific error message."""
    response = client.post("/rooms", json=payload)
    assert response.status_code == 400
    assert message in response.get_json()["error"]


def test_create_room_rejects_non_object_body(client):
    """A JSON body that is not an object (here a list) is rejected with 400."""
    response = client.post("/rooms", json=[1, 2, 3])
    assert response.status_code == 400


def test_create_room_rejects_invalid_json(client):
    """Malformed JSON is rejected with a 400 error instead of crashing the service."""
    response = client.post("/rooms", data="{not json", content_type="application/json")
    assert response.status_code == 400
    assert "JSON object" in response.get_json()["error"]


# ---------- read ----------

def test_list_rooms_empty(client):
    """Listing rooms on an empty table returns 200 and an empty list."""
    response = client.get("/rooms")
    assert response.status_code == 200
    assert response.get_json() == []


def test_list_rooms_sorted_by_number(client, make_room):
    """Rooms are listed sorted by number, and the trailing-slash URL /rooms/ also works."""
    make_room(number="301")
    make_room(number="101")
    make_room(number="201")
    numbers = [room["number"] for room in client.get("/rooms/").get_json()]  # trailing slash works too
    assert numbers == ["101", "201", "301"]


def test_list_rooms_follows_pagination(client, monkeypatch):
    """Scan results larger than 1 MB come in pages; all pages must be returned."""
    pages = [
        {"Items": [{"room_id": "a", "number": "2"}], "LastEvaluatedKey": {"room_id": "a"}},
        {"Items": [{"room_id": "b", "number": "1"}]},
    ]
    calls = []

    class FakeTable:
        def scan(self, **kwargs):
            calls.append(kwargs)
            return pages[len(calls) - 1]

    fake_resource = type("R", (), {"Table": lambda self, name: FakeTable()})()
    monkeypatch.setattr(rooms_app.boto3, "resource", lambda *a, **k: fake_resource)
    test_client = rooms_app.create_app().test_client()

    body = test_client.get("/rooms").get_json()
    assert [room["room_id"] for room in body] == ["b", "a"]
    assert calls[1] == {"ExclusiveStartKey": {"room_id": "a"}}


def test_get_room(client, make_room):
    """Fetching a room by id returns exactly the room that was created."""
    room = make_room()
    response = client.get(f"/rooms/{room['room_id']}")
    assert response.status_code == 200
    assert response.get_json() == room


def test_get_missing_room_returns_404(client):
    """Fetching an unknown room id returns 404 with a 'not found' error."""
    response = client.get("/rooms/does-not-exist")
    assert response.status_code == 404
    assert "not found" in response.get_json()["error"]


# ---------- update ----------

def test_update_room_partial(client, make_room):
    """PUT changes only the fields sent and keeps every other field unchanged."""
    room = make_room()
    response = client.put(f"/rooms/{room['room_id']}", json={"status": "maintenance", "price": 99})
    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "maintenance"
    assert body["price"] == 99.0
    assert body["number"] == room["number"]  # untouched field kept


def test_update_missing_room_returns_404(client):
    """Updating an unknown room id returns 404."""
    response = client.put("/rooms/nope", json={"price": 10})
    assert response.status_code == 404


def test_update_with_no_fields_returns_400(client, make_room):
    """A PUT containing no updatable fields is rejected with 400 'Nothing to update'."""
    room = make_room()
    response = client.put(f"/rooms/{room['room_id']}", json={"unknown": 1})
    assert response.status_code == 400
    assert "Nothing to update" in response.get_json()["error"]


def test_update_with_invalid_type_returns_400(client, make_room):
    """Updates are validated too: an invalid room type is rejected with 400."""
    room = make_room()
    response = client.put(f"/rooms/{room['room_id']}", json={"type": "castle"})
    assert response.status_code == 400


# ---------- delete ----------

def test_delete_room(client, make_room):
    """Deleting a room returns 204 and the room is gone afterwards (404)."""
    room = make_room()
    assert client.delete(f"/rooms/{room['room_id']}").status_code == 204
    assert client.get(f"/rooms/{room['room_id']}").status_code == 404


def test_delete_missing_room_returns_404(client):
    """Deleting an unknown room id returns 404."""
    assert client.delete("/rooms/nope").status_code == 404


# ---------- errors ----------

def test_unknown_route_returns_json_404(client):
    """Unknown URLs return a JSON 404 body, not Flask's default HTML page."""
    response = client.get("/nowhere")
    assert response.status_code == 404
    assert response.get_json() == {"error": "Not found"}


def test_wrong_method_returns_json_405(client):
    """An unsupported HTTP method returns a JSON 405 body."""
    response = client.patch("/rooms")
    assert response.status_code == 405
    assert response.get_json() == {"error": "Method not allowed"}


def test_database_error_returns_503(client, monkeypatch):
    """When DynamoDB fails, clients get a clean 503 instead of a stack trace."""
    error = ClientError({"Error": {"Code": "ResourceNotFoundException", "Message": "gone"}}, "Scan")

    def boom(*_args, **_kwargs):
        raise error

    # Patch the botocore client call used underneath the resource.
    monkeypatch.setattr("botocore.client.BaseClient._make_api_call", boom)
    response = client.get("/rooms")
    assert response.status_code == 503
    assert response.get_json() == {"error": "Database unavailable, please retry"}


@pytest.mark.parametrize("method", ["put", "delete"])
def test_unexpected_client_error_on_write_returns_503(client, monkeypatch, method):
    """Errors other than 'not found' on update/delete are re-raised and become 503."""
    error = ClientError({"Error": {"Code": "ProvisionedThroughputExceededException", "Message": "slow"}}, "X")

    def boom(*_args, **_kwargs):
        raise error

    monkeypatch.setattr("botocore.client.BaseClient._make_api_call", boom)
    kwargs = {"json": {"price": 5}} if method == "put" else {}
    response = getattr(client, method)("/rooms/some-id", **kwargs)
    assert response.status_code == 503


# ---------- logging ----------

def test_requests_are_logged_as_json(client, capsys):
    """Each request writes one JSON log line with the fields CloudWatch Logs searches rely on."""
    client.get("/health")
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    entry = json.loads(lines[-1])
    assert entry["service"] == "rooms-service"
    assert entry["method"] == "GET"
    assert entry["path"] == "/health"
    assert entry["status"] == 200
    assert entry["level"] == "INFO"
    assert "timestamp" in entry and "duration_ms" in entry


def test_build_logger_is_idempotent():
    """Calling build_logger twice must not add duplicate handlers (duplicate log lines)."""
    logger = rooms_app.build_logger()
    count = len(logger.handlers)
    rooms_app.build_logger()
    assert len(logging.getLogger("rooms-service").handlers) == count
