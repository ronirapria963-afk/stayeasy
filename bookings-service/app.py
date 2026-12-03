"""StayEasy bookings-service.

WHAT: A REST API (Flask) that manages guest bookings in the DynamoDB table
named by BOOKINGS_TABLE. Before a booking is stored it asks rooms-service
(ROOMS_SERVICE_URL) whether the room exists.

WHY: This is the service-to-service call that makes StayEasy a real
microservice system. It also hosts /health/deep, the endpoint the load
balancer health check reaches through nginx, so one check covers
nginx -> bookings-service -> DynamoDB and -> rooms-service.

Endpoints:
    GET    /bookings            list bookings (newest check-in first)
    POST   /bookings            create a booking
    GET    /bookings/<id>       fetch one booking
    PUT    /bookings/<id>       update a booking (partial updates allowed)
    DELETE /bookings/<id>       cancel (delete) a booking
    GET    /health              shallow liveness check
    GET    /health/deep         200 only if DynamoDB and rooms-service are reachable
"""

import json
import logging
import os
import sys
import time
import uuid
from datetime import date, datetime, timezone

import boto3
from urllib.parse import quote

import requests
from botocore.exceptions import BotoCoreError, ClientError
from flask import Flask, g, jsonify, request

SERVICE_NAME = "bookings-service"
MAX_GUEST_NAME_LENGTH = 100
MAX_STAY_NIGHTS = 365
# Short timeout: a slow rooms-service must not tie up gunicorn workers.
ROOMS_TIMEOUT_SECONDS = 3


# NOTE: JsonFormatter, StdoutHandler and build_logger are deliberately duplicated in
# rooms-service: each service is built from its own folder (separate Docker build
# context) and must stay deployable on its own, so there is no shared library.


class JsonFormatter(logging.Formatter):
    """Format every log record as one JSON object per line (queryable in CloudWatch Logs Insights)."""

    def format(self, record):
        """Return the record as a JSON string with timestamp, level, service, message and any extra fields."""
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": SERVICE_NAME,
            "message": record.getMessage(),
        }
        # Request logs attach structured fields through `extra={"fields": {...}}`.
        entry.update(getattr(record, "fields", {}))
        return json.dumps(entry)


class StdoutHandler(logging.StreamHandler):
    """A StreamHandler that always writes to the *current* sys.stdout (works with pytest capture)."""

    @property
    def stream(self):
        """Look up sys.stdout on every write instead of caching it at start-up."""
        return sys.stdout

    @stream.setter
    def stream(self, _value):
        """Ignore the stream that StreamHandler.__init__ tries to set."""
        pass


def build_logger():
    """Create a stdout logger; Docker captures stdout and EB ships it to CloudWatch."""
    logger = logging.getLogger(SERVICE_NAME)
    if not logger.handlers:  # avoid duplicate handlers (duplicate log lines) when create_app() runs twice in tests
        handler = StdoutHandler()
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))
        logger.propagate = False
    return logger


class ValidationError(Exception):
    """Raised when a request is invalid; becomes HTTP 400."""


class ConflictError(Exception):
    """Raised when a booking overlaps another booking for the same room; becomes HTTP 409."""


class DependencyError(Exception):
    """Raised when rooms-service cannot be reached; becomes HTTP 503."""


def parse_date(value, field):
    """Parse an ISO date string (YYYY-MM-DD) or raise ValidationError naming the field."""
    if not isinstance(value, str):
        raise ValidationError(f"'{field}' must be a date in YYYY-MM-DD format")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError(f"'{field}' must be a date in YYYY-MM-DD format") from None


def validate_booking(data):
    """Validate a complete booking (after merging for updates) and return the cleaned fields."""
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object")

    missing = [f for f in ("room_id", "guest_name", "check_in", "check_out") if not data.get(f)]
    if missing:
        raise ValidationError(f"Missing required field(s): {', '.join(missing)}")

    guest_name = str(data["guest_name"]).strip()
    if not guest_name or len(guest_name) > MAX_GUEST_NAME_LENGTH:
        raise ValidationError(f"'guest_name' must be 1-{MAX_GUEST_NAME_LENGTH} characters")

    check_in = parse_date(data["check_in"], "check_in")
    check_out = parse_date(data["check_out"], "check_out")
    if check_out <= check_in:
        raise ValidationError("'check_out' must be after 'check_in'")
    if (check_out - check_in).days > MAX_STAY_NIGHTS:
        raise ValidationError(f"A stay cannot be longer than {MAX_STAY_NIGHTS} nights")

    return {
        "room_id": str(data["room_id"]),
        "guest_name": guest_name,
        # Store normalised ISO strings so they sort and compare correctly as text.
        "check_in": check_in.isoformat(),
        "check_out": check_out.isoformat(),
    }


def create_app():
    """Application factory (tests build a fresh app inside moto's mock)."""
    app = Flask(__name__)
    app.url_map.strict_slashes = False  # nginx forwards /api/bookings/ as /bookings/
    logger = build_logger()

    region = os.environ.get("AWS_REGION", "us-east-1")
    table_name = os.environ.get("BOOKINGS_TABLE", "stayeasy-bookings")
    table = boto3.resource("dynamodb", region_name=region).Table(table_name)
    rooms_url = os.environ.get("ROOMS_SERVICE_URL", "http://rooms-service:5000").rstrip("/")

    def room_exists(room_id):
        """Ask rooms-service whether a room exists.

        Returns True/False; raises DependencyError if rooms-service is down,
        so the client sees 503 (try again) rather than a misleading 400.
        """
        # Percent-encode the id (including "/" and ".") so user input like "../health"
        # cannot change which rooms-service endpoint is called.
        url = f"{rooms_url}/rooms/{quote(room_id, safe='')}"
        try:
            response = requests.get(url, timeout=ROOMS_TIMEOUT_SECONDS)
        except requests.RequestException as error:
            raise DependencyError(f"rooms-service unreachable: {error}") from error
        if response.status_code == 200:
            return True
        if response.status_code == 404:
            return False
        raise DependencyError(f"rooms-service returned {response.status_code}")

    def all_bookings():
        """Scan the whole table, following DynamoDB pagination."""
        items, kwargs = [], {}
        while True:
            page = table.scan(**kwargs)
            items.extend(page.get("Items", []))
            if "LastEvaluatedKey" not in page:
                return items
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def check_no_overlap(booking, ignore_id=None):
        """Reject double-booking: two stays in one room overlap if each starts before the other ends.

        ISO date strings compare correctly as text, so no parsing is needed here.
        (A scan is fine at this scale; a production system would use a GSI on room_id.)
        """
        for other in all_bookings():
            if other["booking_id"] == ignore_id or other["room_id"] != booking["room_id"]:
                continue
            if other["check_in"] < booking["check_out"] and booking["check_in"] < other["check_out"]:
                raise ConflictError(
                    f"Room is already booked from {other['check_in']} to {other['check_out']}"
                )

    @app.before_request
    def start_timer():
        """Remember when the request started so the access log can show its duration."""
        g.start_time = time.perf_counter()

    @app.after_request
    def log_request(response):
        """One structured access-log line per request."""
        duration_ms = round((time.perf_counter() - g.get("start_time", time.perf_counter())) * 1000, 2)
        logger.info(
            "request",
            extra={
                "fields": {
                    "method": request.method,
                    "path": request.path,
                    "status": response.status_code,
                    "duration_ms": duration_ms,
                }
            },
        )
        return response

    @app.errorhandler(ValidationError)
    def handle_validation(error):
        """Invalid input -> 400 with a message that is safe to show to the user."""
        return jsonify(error=str(error)), 400

    @app.errorhandler(ConflictError)
    def handle_conflict(error):
        """Overlapping booking -> 409 Conflict."""
        return jsonify(error=str(error)), 409

    @app.errorhandler(DependencyError)
    def handle_dependency(error):
        """rooms-service unreachable -> 503 so the client knows to retry (not the client's fault)."""
        logger.error("dependency_error", extra={"fields": {"error": str(error)}})
        return jsonify(error="Rooms service unavailable, please retry"), 503

    @app.errorhandler(ClientError)
    @app.errorhandler(BotoCoreError)
    def handle_aws_error(error):
        """DynamoDB failure -> 503. Details are logged for operators but not leaked to clients."""
        logger.error("dynamodb_error", extra={"fields": {"error": str(error)}})
        return jsonify(error="Database unavailable, please retry"), 503

    @app.errorhandler(404)
    def handle_not_found(_error):
        """Unknown route -> JSON 404 (instead of Flask's HTML page) so API clients can parse it."""
        return jsonify(error="Not found"), 404

    @app.errorhandler(405)
    def handle_method_not_allowed(_error):
        """Wrong HTTP method -> JSON 405."""
        return jsonify(error="Method not allowed"), 405

    @app.get("/health")
    def health():
        """Shallow liveness check used by the Docker healthcheck."""
        return jsonify(status="ok", service=SERVICE_NAME)

    @app.get("/health/deep")
    def health_deep():
        """Dependency check used by the load balancer (via nginx /health).

        Returns 200 only when DynamoDB answers AND rooms-service /health is 200.
        BREAK_HEALTH=true forces a 500: it exists ONLY so the failed-deploy demo
        can prove that Immutable deployments reject an unhealthy release.
        """
        if os.environ.get("BREAK_HEALTH", "false").lower() == "true":
            logger.warning("health_forced_failure", extra={"fields": {"reason": "BREAK_HEALTH=true"}})
            return jsonify(status="broken", reason="BREAK_HEALTH is set"), 500

        checks = {}
        try:
            table.load()  # DescribeTable: cheap, proves credentials + network + table exist
            checks["dynamodb"] = "ok"
        except (ClientError, BotoCoreError) as error:
            checks["dynamodb"] = f"error: {type(error).__name__}"
        try:
            response = requests.get(f"{rooms_url}/health", timeout=ROOMS_TIMEOUT_SECONDS)
            checks["rooms_service"] = "ok" if response.status_code == 200 else f"status {response.status_code}"
        except requests.RequestException as error:
            checks["rooms_service"] = f"error: {type(error).__name__}"

        healthy = all(value == "ok" for value in checks.values())
        if not healthy:
            logger.warning("health_check_failed", extra={"fields": {"checks": checks}})
        return jsonify(status="ok" if healthy else "degraded", checks=checks), 200 if healthy else 503

    @app.get("/bookings")
    def list_bookings():
        """All bookings, sorted by check-in date (newest first) for the UI."""
        items = sorted(all_bookings(), key=lambda b: b.get("check_in", ""), reverse=True)
        return jsonify(items)

    @app.post("/bookings")
    def create_booking():
        """Validate, confirm the room exists, reject overlaps, then store."""
        booking = validate_booking(request.get_json(silent=True))
        if not room_exists(booking["room_id"]):
            raise ValidationError(f"Room {booking['room_id']} does not exist")
        check_no_overlap(booking)
        booking["booking_id"] = str(uuid.uuid4())
        booking["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        table.put_item(Item=booking)
        return jsonify(booking), 201

    @app.get("/bookings/<booking_id>")
    def get_booking(booking_id):
        """Fetch one booking by id; 404 if it does not exist."""
        item = table.get_item(Key={"booking_id": booking_id}).get("Item")
        if item is None:
            return jsonify(error=f"Booking {booking_id} not found"), 404
        return jsonify(item)

    @app.put("/bookings/<booking_id>")
    def update_booking(booking_id):
        """Merge the supplied fields into the existing booking and re-validate the whole thing.

        WHY merge-then-validate: a date change must still satisfy check_out > check_in
        against the stored value of the other date.
        """
        existing = table.get_item(Key={"booking_id": booking_id}).get("Item")
        if existing is None:
            return jsonify(error=f"Booking {booking_id} not found"), 404
        changes = request.get_json(silent=True)
        if not isinstance(changes, dict):
            raise ValidationError("Request body must be a JSON object")
        # Only these fields may be changed by a client: booking_id and created_at are server-owned.
        editable = {k: v for k, v in changes.items() if k in ("room_id", "guest_name", "check_in", "check_out")}
        if not editable:
            raise ValidationError("Nothing to update: supply room_id, guest_name, check_in or check_out")

        updated = validate_booking({**existing, **editable})
        if updated["room_id"] != existing["room_id"] and not room_exists(updated["room_id"]):
            raise ValidationError(f"Room {updated['room_id']} does not exist")
        check_no_overlap(updated, ignore_id=booking_id)

        # Merge so server-owned fields (booking_id, created_at) are kept.
        item = {**existing, **updated}
        try:
            # Condition: fail rather than resurrect a booking that was cancelled meanwhile.
            table.put_item(Item=item, ConditionExpression="attribute_exists(booking_id)")
        except ClientError as error:
            if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return jsonify(error=f"Booking {booking_id} not found"), 404
            raise
        return jsonify(item)

    @app.delete("/bookings/<booking_id>")
    def delete_booking(booking_id):
        """Cancel a booking; 404 if it was not there."""
        try:
            table.delete_item(Key={"booking_id": booking_id}, ConditionExpression="attribute_exists(booking_id)")
        except ClientError as error:
            if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return jsonify(error=f"Booking {booking_id} not found"), 404
            raise
        return "", 204

    return app


# Module-level app object for gunicorn ("app:app").
app = create_app()
