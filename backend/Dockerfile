FROM python:3.12-slim

WORKDIR /app

# FASE 31: OCR. Opcional no código (sem o binário o arquivo fica
# `ocr_indisponivel`), mas a imagem de produção já o traz, com português.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-por \
    && rm -rf /var/lib/apt/lists/*

# Dependências primeiro (cache de layer)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
