# Build from the repo root: docker build -f app/Dockerfile -t credit-risk-app .
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1

COPY requirements.lock app/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock

COPY app/main.py ./
COPY app/.streamlit .streamlit

RUN useradd --create-home app
USER app

EXPOSE 8501
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=4)"]
CMD ["streamlit", "run", "main.py", "--server.address=0.0.0.0", "--server.port=8501"]
