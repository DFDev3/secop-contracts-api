# The API as a Docker image (design note D8). Only the API: migrations, the import and the key
# command run from our machine, against whichever database DATABASE_URL points to.
#
#   docker compose up -d --build api      build it and run it next to the local database

# Stage 1: install the libraries. Nothing from this stage reaches the image unless it's copied.
FROM python:3.13-slim-trixie AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /bin/uv
WORKDIR /srv
# Use the Python of this image, and compile the libraries now, so the container starts faster.
ENV UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
# Before our code, which changes far more often: Docker reuses this step until these files change.
COPY pyproject.toml uv.lock ./
# --locked: the exact versions of uv.lock, or fail. --no-default-groups: only what the API uses.
RUN uv sync --locked --no-default-groups --no-cache

# Stage 2: the image itself.
FROM python:3.13-slim-trixie
# Shown in GitHub's registry, and links the image to this repository.
LABEL org.opencontainers.image.source="https://github.com/DFDev3/secop-contracts-api" \
      org.opencontainers.image.description="The SECOP Contracts API"
WORKDIR /srv
# A user without administrator rights, so a break-in can't change the code or the system.
RUN useradd --system --no-create-home api
COPY --from=build /srv/.venv .venv
COPY start.sh .
COPY app app
# PYTHONUNBUFFERED: each log line leaves at once, so none is lost if the process dies.
ENV PATH="/srv/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER api
EXPOSE 8080
CMD ["sh", "start.sh"]
