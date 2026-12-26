#!/usr/bin/env bash
set -euo pipefail

DEST_DIR="${1:-./models/sensevoice}"
MODEL_ARCHIVE="sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17.tar.bz2"
MODEL_URL="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/${MODEL_ARCHIVE}"

mkdir -p "$DEST_DIR"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "Downloading ${MODEL_ARCHIVE}..."
curl -fSL -o "${TMP_DIR}/${MODEL_ARCHIVE}" "$MODEL_URL"

echo "Extracting to ${DEST_DIR}..."
tar -xjf "${TMP_DIR}/${MODEL_ARCHIVE}" -C "$TMP_DIR"
EXTRACTED_DIR="${TMP_DIR}/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"

cp "${EXTRACTED_DIR}/model.int8.onnx" "${DEST_DIR}/model.int8.onnx"
cp "${EXTRACTED_DIR}/tokens.txt" "${DEST_DIR}/tokens.txt"
echo "Done: ${DEST_DIR}/model.int8.onnx and tokens.txt"
