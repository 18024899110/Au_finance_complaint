FROM python:3.12.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/work \
    XDG_CACHE_HOME=/work/.cache \
    XDG_CONFIG_HOME=/work/.config

RUN apt-get update \
    && apt-get install --no-install-recommends --yes \
        libreoffice-writer \
        poppler-utils \
        tesseract-ocr \
        tesseract-ocr-eng \
        img2pdf \
    && rm -rf /var/lib/apt/lists/* \
    && addgroup --system --gid 10001 sanitizer \
    && adduser --system --uid 10001 --ingroup sanitizer sanitizer

WORKDIR /app

COPY services/document-sanitizer/requirements.lock /tmp/requirements.lock
RUN python -m pip install --requirement /tmp/requirements.lock

COPY services/document-sanitizer/entrypoint.py /app/entrypoint.py

USER sanitizer

EXPOSE 8080

CMD ["uvicorn", "entrypoint:app", "--host", "0.0.0.0", "--port", "8080"]
