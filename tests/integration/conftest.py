"""Fixtures for the integration tests (run in CI against docker-compose.test.yml).

WHAT: creates the two DynamoDB tables in moto server, then waits until the
whole stack reports healthy through nginx before any test runs.

WHY wait on /health: it is the same deep check the AWS load balancer uses, so
if it passes here we know nginx, both APIs and the database are wired correctly.
"""

import os
import time

import boto3
import pytest
import requests

BASE_URL = os.environ.get("STAYEASY_URL", "http://localhost:8080")
MOTO_URL = os.environ.get("MOTO_URL", "http://localhost:5050")
STARTUP_TIMEOUT_SECONDS = 120


def create_tables():
    """Create the tables in moto (idempotent: an existing table is fine)."""
    dynamodb = boto3.client(
        "dynamodb",
        endpoint_url=MOTO_URL,
        region_name="us-east-1",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
    )
    for name, key in (("stayeasy-rooms", "room_id"), ("stayeasy-bookings", "booking_id")):
        try:
            dynamodb.create_table(
                TableName=name,
                KeySchema=[{"AttributeName": key, "KeyType": "HASH"}],
                AttributeDefinitions=[{"AttributeName": key, "AttributeType": "S"}],
                BillingMode="PAY_PER_REQUEST",
            )
        except dynamodb.exceptions.ResourceInUseException:
            pass


@pytest.fixture(scope="session", autouse=True)
def stack_ready():
    """Block until the stack is healthy, or fail with the last status seen."""
    deadline = time.time() + STARTUP_TIMEOUT_SECONDS
    last = "no response"
    tables_created = False
    while time.time() < deadline:
        try:
            if not tables_created:
                create_tables()
                tables_created = True
            response = requests.get(f"{BASE_URL}/health", timeout=3)
            if response.status_code == 200:
                return
            last = f"{response.status_code} {response.text[:200]}"
        except Exception as error:  # noqa: BLE001 - any failure here just means "not ready yet"
            last = repr(error)
        time.sleep(2)
    pytest.fail(f"Stack not healthy after {STARTUP_TIMEOUT_SECONDS}s: {last}")


@pytest.fixture
def base_url():
    """The stack's URL through nginx (STAYEASY_URL, default http://localhost:8080)."""
    return BASE_URL
