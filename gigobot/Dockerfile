FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY gigobot/requirements.txt .
RUN pip install -r requirements.txt
COPY gigobot ./gigobot
COPY scripts ./scripts
RUN mkdir -p /app/data/gigo
ENV GIGO_DASHBOARD_HOST=0.0.0.0
CMD ["python", "-m", "gigobot.main", "run", "--dashboard"]
