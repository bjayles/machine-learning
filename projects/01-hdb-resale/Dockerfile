# The demo and its API, sealed with the model (Resale Flat Check).
#
#   docker build -t resale-flat-check .                  build the image
#   docker run --rm -p 8000:8000 resale-flat-check       run it: http://127.0.0.1:8000
#
# Needs the pipeline's outputs in this folder (`uv run dvc pull`): they're copied in, so
# the running container needs neither AWS access nor the network. .dockerignore lists
# what may be copied. Base images are pinned by digest: a tag can be moved.

# --- Stage 1, the workshop: install the libraries and our code. Thrown away afterwards
FROM python:3.12.16-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.10@sha256:2bb3ebca0a796a155094a27773d290c4b074572e6107f171d88d086682fd2500 /uv /usr/local/bin/uv
WORKDIR /app
# Use the image's own Python, and compile now what would slow down the first start
ENV UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1

# The libraries first, exactly as locked: Docker reuses this slow step until they change
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-default-groups --extra api --no-install-project

# Then our code, which changes often and installs fast
COPY README.md ./
COPY src ./src
RUN uv sync --locked --no-default-groups --extra api --no-editable

# --- Stage 2, what ships: Python, the installed libraries and code, the model
FROM python:3.12.16-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
WORKDIR /app
COPY --from=build /app/.venv ./.venv

# The pipeline's outputs, at the paths the code expects
COPY models/model.pkl models/places.json ./models/
COPY metrics/price_range.json ./metrics/
COPY data/raw/snapshot.json ./data/raw/

# On AWS Lambda, an extension passes each request to the server; elsewhere it's ignored
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:1.1.0@sha256:17cfd08eff1dfea3f6a9a1e9c65fdac80aa4919b6085e746615530f43f57d2f1 /lambda-adapter /opt/extensions/lambda-adapter
ENV AWS_LWA_PORT=8000
# Lambda has no shared memory: tell joblib (used by scikit-learn) not to look for it
ENV JOBLIB_MULTIPROCESSING=0

# An account without any rights: a flaw in a library couldn't change the files
USER nobody

# 0.0.0.0: accept requests from outside the container, not only from inside it
EXPOSE 8000
CMD ["/app/.venv/bin/hdb-resale", "serve", "--host", "0.0.0.0"]
