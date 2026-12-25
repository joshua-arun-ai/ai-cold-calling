# Image for the calling engine on Cloud Run (see docs/DEPLOY.md).
# Build the light image for outbound calls through Vapi:   docker build .
# Build with the Pipecat bot included:                       docker build --build-arg EXTRAS=pipecat .
FROM python:3.12-slim

ARG EXTRAS=none
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY engine ./engine

# Installed in place so call records land in /app/calls, where a storage bucket can be mounted.
# tzdata makes sure UK calling hours are worked out correctly inside the container.
RUN if [ "$EXTRAS" = "none" ]; then pip install -e . tzdata; else pip install -e ".[$EXTRAS]" tzdata; fi \
    && mkdir -p /app/calls \
    && useradd --create-home --uid 10001 engine \
    && chown engine /app/calls

USER engine

# Keys come from Secret Manager at run time, never from the image.
# The default command only reports which settings reached the container.
ENTRYPOINT ["python"]
CMD ["-m", "engine.cloud", "check", "--target", "outbound"]
