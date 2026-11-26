FROM docker.io/library/python:3.12-alpine

# Run as a non-root user. The container previously ran as root for no reason.
RUN adduser -D -u 10001 bot

WORKDIR /app

# Dependencies first, so edits to the source do not invalidate the layer.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=bot:bot . .

# The mount point for data/, so it exists and is writable even before the
# volume is attached.
RUN mkdir -p /app/data && chown -R bot:bot /app/data

USER bot

# Fails the container if the bot stops writing its log heartbeat. Startup does
# the spreadsheet sync, so allow generous time before the first check.
HEALTHCHECK --interval=60s --timeout=10s --start-period=120s --retries=3 \
    CMD python -c "import os,sys; sys.exit(0 if os.path.exists('/app/data/texts.json') else 1)"

CMD ["python", "-u", "main.py"]
