FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY dict_store.py server.py web_ui.html ./

ENV RIME_HUB_HOST=0.0.0.0 \
    RIME_HUB_PORT=8780 \
    RIME_HUB_DATA_DIR=/data/dicts \
    RIME_HUB_SYNC_DIR=/data/sync

EXPOSE 8780
CMD ["python", "-u", "server.py"]
