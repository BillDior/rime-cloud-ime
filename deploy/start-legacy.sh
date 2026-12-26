#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${SCRIPT_DIR}/.env"
MODEL_DIR="${SCRIPT_DIR}/models/sensevoice"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "ERROR: 未找到 ${ENV_FILE}，请先执行 cp deploy/.env.example deploy/.env 并填入强随机 Token。" >&2
  exit 1
fi

if grep -Eq 'replace-with-strong-random-' "$ENV_FILE"; then
  echo "ERROR: ${ENV_FILE} 中仍包含占位符 Token，请替换为强随机密钥后再部署。" >&2
  exit 1
fi

if [[ ! -f "${MODEL_DIR}/model.int8.onnx" && ! -f "${MODEL_DIR}/model.onnx" ]]; then
  echo "未检测到 SenseVoice 模型，正在下载至 ${MODEL_DIR}..."
  bash "${REPO_ROOT}/services/voice-asr/download_model.sh" "$MODEL_DIR"
fi

echo "启动 rime-hub 与 voice-asr 容器..."
docker compose -f "${SCRIPT_DIR}/docker-compose.yml" --env-file "$ENV_FILE" up -d --build

echo "检查服务健康状态..."
for i in $(seq 1 15); do
  hub_ok=0
  asr_ok=0
  curl -fsS --max-time 3 "http://127.0.0.1:8780/health" >/dev/null 2>&1 && hub_ok=1
  curl -fsS --max-time 3 "http://127.0.0.1:8781/health" >/dev/null 2>&1 && asr_ok=1
  if [[ "$hub_ok" -eq 1 && "$asr_ok" -eq 1 ]]; then
    echo "OK: rime-hub (8780) 与 voice-asr (8781) 均已就绪。"
    exit 0
  fi
  sleep 2
done

echo "WARNING: 健康探针超时，请检查 docker compose -f deploy/docker-compose.yml logs" >&2
exit 1
