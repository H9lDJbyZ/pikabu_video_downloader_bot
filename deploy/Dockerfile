FROM dockerhub.timeweb.cloud/library/python:3.11.5-slim
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
RUN apt-get update && apt-get upgrade -y && apt-get install -y \
    sqlite3 \
    curl \
    libcurl4-openssl-dev \
    libssl-dev \
    gcc \
    libglib2.0-0 \
    libnss3 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    libcups2 \
    libdrm2 \
    libgbm1 \
    libxkbcommon0 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxrandr2 \
    libpango-1.0-0 \
    libcairo2 \
    libasound2 \
    libexpat1 \
    && rm -rf /var/lib/apt/lists/*
# RUN python -m pip install --upgrade pip
COPY requirements.txt .
RUN python -m pip install -r requirements.txt
# RUN python -m pip uninstall -y pycurl
RUN python -m pip install --compile --global-option="--with-openssl" --no-cache-dir pycurl
RUN python -m playwright install chromium
RUN python -m playwright install-deps chromium
RUN update-ca-certificates
WORKDIR /app
# COPY ./sources /app