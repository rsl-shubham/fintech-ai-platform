FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY ai-sre-agent/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu "torch>=2.2,<3.0" && \
    pip install --no-cache-dir -r /app/requirements.txt

COPY ai-sre-agent /app

EXPOSE 8090 8501

CMD ["python", "-m", "boss.server"]
