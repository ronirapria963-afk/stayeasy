"""Shared pytest fixtures for rooms-service.

WHAT: Every test gets a fresh Flask test client backed by an in-memory fake
DynamoDB (moto's `mock_aws`).

WHY: Unit tests must be fast, repeatable and must never touch a real AWS
account (the lab budget is small and credentials are temporary).
"""

import os
import sys

import boto3
import pytest
from moto import mock_aws

# Make `import app` work when pytest is run from the service folder or the repo root.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Dummy credentials and region so boto3 never looks for a real profile.
os.environ.update(
    {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_SESSION_TOKEN": "testing",
        "AWS_DEFAULT_REGION": "us-east-1",
        "AWS_REGION": "us-east-1",
        "ROOMS_TABLE": "test-rooms",
    }
)
os.environ.pop("AWS_ENDPOINT_URL_DYNAMODB", None)  # never point unit tests at a real endpoint

import app as rooms_app  # noqa: E402  (must be imported after the env vars above)


@pytest.fixture
def table():
    """Create the rooms table inside moto and yield it."""
    with mock_aws():
        dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
        tbl = dynamodb.create_table(
            TableName="test-rooms",
            KeySchema=[{"AttributeName": "room_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "room_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        yield tbl


@pytest.fixture
def client(table):
    """A Flask test client whose boto3 resource is bound to the moto table."""
    flask_app = rooms_app.create_app()
    flask_app.config["TESTING"] = True
    return flask_app.test_client()


@pytest.fixture
def make_room(client):
    """Helper that creates a room through the API and returns its JSON."""

    def _make(**overrides):
        body = {"number": "101", "type": "double", "price": 120.5}
        body.update(overrides)
        response = client.post("/rooms", json=body)
        assert response.status_code == 201, response.get_json()
        return response.get_json()

    return _make
