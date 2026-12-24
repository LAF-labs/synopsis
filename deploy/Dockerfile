# The page
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# The speech library. Speaker separation with Nemotron is newer than the last release (2.0.4),
# so it is built from a fixed commit. Replace this stage with the package from PyPI once 2.0.5 is out.
FROM python:3.12-slim AS speech
RUN apt-get update && apt-get install -y --no-install-recommends build-essential cmake git
# Only the library. The command-line programs take longer to build and download one more library, for microphones.
ENV SHERPA_ONNX_CMAKE_ARGS="-DCMAKE_BUILD_TYPE=Release -DSHERPA_ONNX_ENABLE_BINARY=OFF -DSHERPA_ONNX_ENABLE_PORTAUDIO=OFF"
RUN pip wheel --no-deps --wheel-dir /wheels \
    "git+https://github.com/k2-fsa/sherpa-onnx@ad851e937bf70b2f8fa6eb6d94aa52c1989d86e4"
# For company accounts. There is no ready package for ARM64, so there it is compiled.
RUN apt-get install -y --no-install-recommends libldap-dev libsasl2-dev \
    && pip wheel --no-deps --wheel-dir /wheels "bonsai>=1.6"

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libldap2 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=speech /wheels /wheels
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY server/ server/
RUN pip install --no-cache-dir /wheels/*.whl ".[ldap]" && rm -rf /wheels
COPY --from=web /web/dist web/dist
RUN useradd --uid 10001 synopsis && mkdir -p /data /key /models && chown synopsis /data /key /models
USER synopsis
ENV SYNOPSIS_DATA_DIR=/data SYNOPSIS_KEY_FILE=/key/master.key SYNOPSIS_MODELS_DIR=/models SYNOPSIS_WEB_DIR=/app/web/dist
VOLUME ["/data", "/key", "/models"]
EXPOSE 8800
CMD ["synopsis", "serve", "--host", "0.0.0.0", "--proxy", "*"]
