# The API as a Docker image (design note D8). Only the API: migrations, the import and the key
# command run from our machine, against whichever database DATABASE_URL points to.
#
#   docker build -t secop-api .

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
WORKDIR /srv
# A user without administrator rights, so a break-in can't change the code or the system.
RUN useradd --system --no-create-home api
COPY --from=build /srv/.venv .venv
COPY app app
# PYTHONUNBUFFERED: each log line leaves at once, so none is lost if the process dies.
ENV PATH="/srv/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER api
EXPOSE 8080
# 0.0.0.0: accept requests from outside the container, not only from inside it.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
