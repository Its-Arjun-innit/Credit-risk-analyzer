# Build from the repo root: docker build -f api/Dockerfile -t credit-risk-api .
FROM python:3.12-slim

WORKDIR /app
# One thread per request: scoring one loan gains nothing from more, and the saved model asks for 12.
ENV PYTHONUNBUFFERED=1 OMP_THREAD_LIMIT=1

COPY requirements.lock api/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock

# db.py is imported for the project path. Nothing here opens a database connection.
COPY src/db.py src/decide.py src/evaluate.py src/explain.py src/features.py src/profit.py src/train.py src/
COPY api/main.py api/
COPY models/bundle.joblib models/

RUN useradd --no-create-home app
USER app

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
