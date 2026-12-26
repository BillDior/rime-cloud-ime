FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY recognizer.py server.py ./

ENV VOICE_ASR_HOST=0.0.0.0 \
    VOICE_ASR_PORT=8781 \
    SENSEVOICE_MODEL_DIR=/models/sensevoice \
    SENSEVOICE_THREADS=2

EXPOSE 8781
CMD ["python", "-u", "server.py"]
