FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
RUN apt-get update && apt-get upgrade -y && apt-get install -y \
    sqlite3 \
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
    libxml2 \
    libxslt1.1 \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN python -m pip install --upgrade pip
RUN PYCURL_SSL_LIBRARY=openssl python -m pip install --no-cache-dir -r requirements.txt
RUN python -m playwright install chromium
RUN update-ca-certificates
WORKDIR /app
COPY ./sources /app
