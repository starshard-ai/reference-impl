# SPDX-License-Identifier: Apache-2.0
FROM python:3.12-slim

RUN useradd -r -u 1000 hub && mkdir -p /data && chown -R hub:hub /data

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/

USER hub
EXPOSE 8080

ENV HUB_HOST=0.0.0.0 HUB_PORT=8080 HUB_DB_PATH=/data/hub.sqlite
HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2).read()" || exit 1

CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8080"]
