"""StayEasy rooms-service.

WHAT: A small REST API (Flask) that manages hotel rooms stored in the DynamoDB
table named by the ROOMS_TABLE environment variable.

WHY: Rooms are owned by exactly one microservice so that the data model can
change and be deployed independently of bookings. The bookings-service asks
this service (over HTTP) whether a room exists instead of reading the table
itself, which keeps the services loosely coupled.

Endpoints:
    GET    /rooms            list all rooms
    POST   /rooms            create a room
    GET    /rooms/<id>       fetch one room
    PUT    /rooms/<id>       update a room (partial updates allowed)
    DELETE /rooms/<id>       delete a room
    GET    /health           shallow liveness check (process is up)

Credentials come from the boto3 default chain: the EC2 instance profile on AWS,
moto's in-process mock in unit tests, and dummy keys + moto server in the CI
integration tests. No keys are ever stored in code or config.
"""

import json
import logging
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from flask import Flask, g, jsonify, request

SERVICE_NAME = "rooms-service"

# Allowed values are fixed sets so that the UI and the API agree on them and
# bad data never reaches the database.
VALID_TYPES = {"single", "double", "suite"}
VALID_STATUSES = {"available", "maintenance"}
MAX_ROOM_NUMBER_LENGTH = 10
MAX_PRICE = Decimal("100000")


# NOTE: JsonFormatter, StdoutHandler and build_logger are deliberately duplicated in
# bookings-service: each service is built from its own folder (separate Docker build
# context) and must stay deployable on its own, so there is no shared library.


class JsonFormatter(logging.Formatter):
    """Format every log record as one JSON object per line.

    WHY: CloudWatch Logs Insights can query JSON fields directly (for example
    `filter status >= 500`), which plain text lines would not allow.
    """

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
    """A StreamHandler that always writes to the *current* sys.stdout.

    WHY: a plain StreamHandler(sys.stdout) keeps the stream object from import
    time, so output redirected later (pytest's capsys) would be missed.
    """

    @property
    def stream(self):
        """Look up sys.stdout on every write instead of caching it at start-up."""
        return sys.stdout

    @stream.setter
    def stream(self, _value):
        """Ignore the stream that StreamHandler.__init__ tries to set."""
        pass  # ignore the stream StreamHandler.__init__ tries to set


def build_logger():
    """Create a stdout logger; Docker captures stdout and EB ships it to CloudWatch."""
    logger = logging.getLogger(SERVICE_NAME)
    if not logger.handlers:  # avoid duplicate handlers when create_app() runs twice in tests
        handler = StdoutHandler()
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))
        logger.propagate = False
    return logger


class ValidationError(Exception):
    """Raised when a request body is invalid; turned into an HTTP 400."""


def room_sort_key(room):
    """Natural sort key for room numbers, so "9" comes before "10" and "101A" after "101".

    Numeric part first (rooms without a leading number go last), then the full text as a tie-breaker.
    """
    number = str(room.get("number", ""))
    digits = ""
    for char in number:
        if not char.isdigit():
            break
        digits += char
    return (0, int(digits), number) if digits else (1, 0, number)


def serialize(item):
    """Convert a DynamoDB item into JSON-safe types (DynamoDB returns Decimal for numbers)."""
    return {key: (float(value) if isinstance(value, Decimal) else value) for key, value in item.items()}


def validate_room(data, partial=False):
    """Validate and normalise a room payload.

    Args:
        data: the parsed JSON body.
        partial: True for PUT, where only the supplied fields are checked.

    Returns:
        A dict containing only known, cleaned fields.

    Raises:
        ValidationError: with a message that is safe to show to the user.
    """
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object")

    cleaned = {}
    required = ("number", "type", "price")
    if not partial:
        missing = [field for field in required if field not in data]
        if missing:
            raise ValidationError(f"Missing required field(s): {', '.join(missing)}")

    if "number" in data:
        number = str(data["number"]).strip() if data["number"] is not None else ""
        if not number or len(number) > MAX_ROOM_NUMBER_LENGTH:
            raise ValidationError(f"'number' must be 1-{MAX_ROOM_NUMBER_LENGTH} characters")
        cleaned["number"] = number

    if "type" in data:
        if data["type"] not in VALID_TYPES:
            raise ValidationError(f"'type' must be one of: {', '.join(sorted(VALID_TYPES))}")
        cleaned["type"] = data["type"]

    if "price" in data:
        raw = data["price"]
        # bool is a subclass of int in Python, so reject it explicitly.
        if isinstance(raw, bool):
            raise ValidationError("'price' must be a number")
        try:
            # str() first so that floats like 99.99 do not carry binary rounding noise.
            price = Decimal(str(raw)).quantize(Decimal("0.01"))
        except (InvalidOperation, ValueError):
            raise ValidationError("'price' must be a number") from None
        if not price.is_finite() or price <= 0 or price > MAX_PRICE:
            raise ValidationError(f"'price' must be greater than 0 and at most {MAX_PRICE}")
        cleaned["price"] = price

    if "status" in data:
        if data["status"] not in VALID_STATUSES:
            raise ValidationError(f"'status' must be one of: {', '.join(sorted(VALID_STATUSES))}")
        cleaned["status"] = data["status"]
    elif not partial:
        cleaned["status"] = "available"  # sensible default for a new room

    if partial and not cleaned:
        raise ValidationError("Nothing to update: supply at least one of number, type, price, status")
    return cleaned


def create_app():
    """Application factory.

    WHY a factory: unit tests create a fresh app inside moto's mock so the
    boto3 resource is bound to the fake AWS, never to a real account.
    """
    app = Flask(__name__)
    # Accept both /rooms and /rooms/ without a redirect; nginx forwards /api/rooms/ as /rooms/.
    app.url_map.strict_slashes = False
    logger = build_logger()

    region = os.environ.get("AWS_REGION", "us-east-1")
    table_name = os.environ.get("ROOMS_TABLE", "stayeasy-rooms")
    # boto3 reads AWS_ENDPOINT_URL_DYNAMODB itself, which points at moto server in CI.
    table = boto3.resource("dynamodb", region_name=region).Table(table_name)

    @app.before_request
    def start_timer():
        """Remember when the request started so the access log can show its duration."""
        g.start_time = time.perf_counter()

    @app.after_request
    def log_request(response):
        """Write one structured access-log line per request."""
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

    @app.errorhandler(ClientError)
    @app.errorhandler(BotoCoreError)
    def handle_aws_error(error):
        """DynamoDB failure -> 503 (retryable)."""
        # Log the detail for operators, but do not leak AWS internals to clients.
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

    def get_json_body():
        """Parse the body as JSON, returning None (-> 400) instead of raising on bad JSON."""
        return request.get_json(silent=True)

    @app.get("/health")
    def health():
        """Shallow health check: proves the process answers HTTP. Used by Docker and by bookings-service."""
        return jsonify(status="ok", service=SERVICE_NAME)

    @app.get("/rooms")
    def list_rooms():
        """Return every room, naturally sorted by room number (9 before 10) for a stable UI order."""
        items = []
        kwargs = {}
        # Scan is paginated by DynamoDB (1 MB pages); follow LastEvaluatedKey to get everything.
        while True:
            page = table.scan(**kwargs)
            items.extend(page.get("Items", []))
            if "LastEvaluatedKey" not in page:
                break
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        items.sort(key=room_sort_key)
        return jsonify([serialize(item) for item in items])

    @app.post("/rooms")
    def create_room():
        """Create a room with a server-generated UUID."""
        room = validate_room(get_json_body())
        room["room_id"] = str(uuid.uuid4())
        table.put_item(Item=room)
        return jsonify(serialize(room)), 201

    @app.get("/rooms/<room_id>")
    def get_room(room_id):
        """Fetch one room; bookings-service uses this to check that a room exists."""
        item = table.get_item(Key={"room_id": room_id}).get("Item")
        if item is None:
            return jsonify(error=f"Room {room_id} not found"), 404
        return jsonify(serialize(item))

    @app.put("/rooms/<room_id>")
    def update_room(room_id):
        """Update the supplied fields of an existing room."""
        changes = validate_room(get_json_body(), partial=True)
        # Build "SET #f0 = :v0, ..." with placeholders; `type`, `number` and
        # `status` are DynamoDB reserved words, so names must be aliased.
        names = {f"#f{i}": field for i, field in enumerate(changes)}
        values = {f":v{i}": value for i, value in enumerate(changes.values())}
        expression = "SET " + ", ".join(f"#f{i} = :v{i}" for i in range(len(changes)))
        try:
            result = table.update_item(
                Key={"room_id": room_id},
                UpdateExpression=expression,
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
                # Fail instead of silently creating a new item when the room does not exist.
                ConditionExpression="attribute_exists(room_id)",
                ReturnValues="ALL_NEW",
            )
        except ClientError as error:
            if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return jsonify(error=f"Room {room_id} not found"), 404
            raise
        return jsonify(serialize(result["Attributes"]))

    @app.delete("/rooms/<room_id>")
    def delete_room(room_id):
        """Delete a room; 404 if it was not there."""
        try:
            table.delete_item(Key={"room_id": room_id}, ConditionExpression="attribute_exists(room_id)")
        except ClientError as error:
            if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return jsonify(error=f"Room {room_id} not found"), 404
            raise
        return "", 204

    return app


# Module-level app object for gunicorn ("app:app").
app = create_app()
