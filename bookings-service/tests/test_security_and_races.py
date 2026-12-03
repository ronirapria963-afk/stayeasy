"""Tests for input that tries to abuse the rooms-service call, and for update races.

WHY: these cover review findings: a room_id such as "../health" must not be able
to change which rooms-service endpoint is called, and an update must not bring
back a booking that was cancelled in the meantime.
"""

from botocore.exceptions import ClientError

import app as bookings_app


def test_room_id_is_url_encoded_in_rooms_call(client, rooms):
    """A path-traversal room_id is sent percent-encoded and therefore treated as an unknown room (400)."""
    response = client.post(
        "/bookings",
        json={"room_id": "../health", "guest_name": "Eve", "check_in": "2027-01-01", "check_out": "2027-01-02"},
    )
    assert response.status_code == 400
    assert rooms.calls[-1] == "http://rooms.test:5000/rooms/..%2Fhealth"


def test_update_of_booking_cancelled_meanwhile_returns_404(client, make_booking, monkeypatch):
    """If the booking disappears between the read and the write, the conditional put fails -> 404, not a resurrection."""
    booking = make_booking()
    from botocore.client import BaseClient

    original = BaseClient._make_api_call

    def fail_put(self, operation, params):
        if operation == "PutItem":
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException", "Message": "gone"}}, operation)
        return original(self, operation, params)

    monkeypatch.setattr(BaseClient, "_make_api_call", fail_put)
    response = client.put(f"/bookings/{booking['booking_id']}", json={"guest_name": "New Name"})
    assert response.status_code == 404


def test_update_unexpected_put_error_returns_503(client, make_booking, monkeypatch):
    """Any other DynamoDB error during the update is re-raised and reported as 503."""
    booking = make_booking()
    from botocore.client import BaseClient

    original = BaseClient._make_api_call

    def fail_put(self, operation, params):
        if operation == "PutItem":
            raise ClientError({"Error": {"Code": "InternalServerError", "Message": "x"}}, operation)
        return original(self, operation, params)

    monkeypatch.setattr(BaseClient, "_make_api_call", fail_put)
    assert client.put(f"/bookings/{booking['booking_id']}", json={"guest_name": "X"}).status_code == 503
