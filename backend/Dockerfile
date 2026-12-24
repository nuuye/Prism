FROM python:3.12-slim

WORKDIR /app

# git est utilisé (en lecture seule) par DevProjectsScanner pour lire les 5 derniers commits
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY app ./app
COPY data/ai_roadmap_taxonomy.json ./data/ai_roadmap_taxonomy.json

RUN pip install --no-cache-dir .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
