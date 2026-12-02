"""Shared pytest fixtures for bookings-service.

WHAT: A Flask test client backed by moto's fake DynamoDB, plus a fake
rooms-service so tests never make real network calls.

WHY a hand-written fake instead of an HTTP-mocking library: moto also hooks
into HTTP libraries, and two interceptors at once make tests fragile. A small
fake `requests.get` is explicit and easy to read.
"""

import os
import sys

import boto3
import pytest
import requests
from moto import mock_aws

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.update(
    {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_SESSION_TOKEN": "testing",
        "AWS_DEFAULT_REGION": "us-east-1",
        "AWS_REGION": "us-east-1",
        "BOOKINGS_TABLE": "test-bookings",
        "ROOMS_SERVICE_URL": "http://rooms.test:5000",
    }
)
os.environ.pop("AWS_ENDPOINT_URL_DYNAMODB", None)
os.environ.pop("BREAK_HEALTH", None)

import app as bookings_app  # noqa: E402


class FakeResponse:
    """Just enough of requests.Response for the service code."""

    def __init__(self, status_code):
        self.status_code = status_code


class FakeRoomsService:
    """Stands in for rooms-service. Tests add room ids or switch it to 'down'."""

    def __init__(self):
        self.rooms = {"room-1", "room-2"}
        self.down = False          # True -> raise ConnectionError like a dead service
        self.status_override = None  # e.g. 500 -> rooms-service answers with an error
        self.calls = []

    def get(self, url, timeout=None):
        self.calls.append(url)
        assert timeout is not None, "calls to rooms-service must have a timeout"
        if self.down:
            raise requests.ConnectionError("connection refused")
        if self.status_override:
            return FakeResponse(self.status_override)
        if url.endswith("/health"):
            return FakeResponse(200)
        room_id = url.rsplit("/", 1)[-1]
        return FakeResponse(200 if room_id in self.rooms else 404)


@pytest.fixture
def rooms(monkeypatch):
    fake = FakeRoomsService()
    monkeypatch.setattr(bookings_app.requests, "get", fake.get)
    return fake


@pytest.fixture
def table():
    with mock_aws():
        dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
        tbl = dynamodb.create_table(
            TableName="test-bookings",
            KeySchema=[{"AttributeName": "booking_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "booking_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        yield tbl


@pytest.fixture
def client(table, rooms):
    flask_app = bookings_app.create_app()
    flask_app.config["TESTING"] = True
    return flask_app.test_client()


@pytest.fixture
def make_booking(client):
    """Create a booking through the API and return its JSON."""

    def _make(**overrides):
        body = {"room_id": "room-1", "guest_name": "Test Guest", "check_in": "2027-01-10", "check_out": "2027-01-12"}
        body.update(overrides)
        response = client.post("/bookings", json=body)
        assert response.status_code == 201, response.get_json()
        return response.get_json()

    return _make
