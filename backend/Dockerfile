FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV HF_HOME=/app/.cache/huggingface
ENV HF_HUB_CACHE=/app/.cache/huggingface
ENV TRANSFORMERS_CACHE=/app/.cache/huggingface
ENV EASYOCR_MODULE_PATH=/app/.cache/easyocr
ENV PADDLEX_HOME=/app/.cache/paddlex

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends netcat-openbsd libgomp1 libglib2.0-0 libgl1 libsm6 libxext6 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-easyocr.txt requirements-paddleocr.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Local OCR is not in the image: it is an optional add-on the user installs from the app
# (requirements-ocr.txt into the ocr-addon volume, see apps/ai/ocr_addon.py).

COPY requirements-sources.txt ./
RUN pip install --no-cache-dir -r requirements-sources.txt && pip check

COPY . .
RUN sed -i 's/\r$//' /app/entrypoint.sh && chmod +x /app/entrypoint.sh

EXPOSE 8000
