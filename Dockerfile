FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 LIVE_TRADING=false
COPY app.py test_app.py ./
RUN python -m unittest -v
CMD ["python","app.py"]
