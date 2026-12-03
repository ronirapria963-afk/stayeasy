# bookings-service image.
# python:3.12-slim: small Debian base with the same Python version used in CI and locally.
FROM python:3.12-slim

# No .pyc files in the image; unbuffered output so JSON logs reach Docker immediately.
# No pip cache and no pip version check: smaller image, quieter build logs.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# All application files live in /app; later COPY and CMD paths are relative to it.
WORKDIR /app

# Install dependencies first, in their own layer, so code changes do not
# invalidate the (slow) pip install layer in the Docker build cache.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app.py .

# Run as an unprivileged user: a compromised process cannot modify the image or the host easily.
RUN useradd --create-home --uid 10001 appuser
USER appuser

# Documents the internal port gunicorn listens on. It is NOT published to the
# host: only nginx (frontend) publishes a port; this API is reached over the compose network.
EXPOSE 5000

# Shallow liveness check (no curl in slim images, so use Python's urllib).
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/health', timeout=2)" || exit 1

# gunicorn: production WSGI server. 2 workers fit a t3.small next to the other containers.
# graceful-timeout lets in-flight requests finish when Docker stops the container.
CMD ["gunicorn", "--workers", "2", "--bind", "0.0.0.0:5000", "--graceful-timeout", "20", "--timeout", "30", "app:app"]
