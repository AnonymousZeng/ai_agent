FROM python:3.12-slim
ARG PIP_INDEX_URL=https://mirrors.cloud.tencent.com/pypi/simple
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HEJIA_DATA=/var/lib/hejia-ai \
    HEJIA_HTTPS=0 \
    HEJIA_HOST=0.0.0.0 \
    HEJIA_PORT=8769

WORKDIR /app
RUN sed -i 's|deb.debian.org|mirrors.cloud.tencent.com|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fonts-wqy-zenhei \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -i "${PIP_INDEX_URL}" -r requirements.txt \
    && groupadd --gid 10001 hejia \
    && useradd --uid 10001 --gid hejia --no-create-home hejia \
    && install -d -m 0700 -o hejia -g hejia /var/lib/hejia-ai

COPY app/ ./app/
COPY web/ ./web/
USER 10001:10001
EXPOSE 8769
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8769", "--proxy-headers"]
