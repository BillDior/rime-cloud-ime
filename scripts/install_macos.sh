#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUNDLE_DIR="${1:-${SCRIPT_DIR}/../dist/macos}"
TARGET_DIR="${2:-${HOME}/Library/Rime}"

if [[ ! -d "$BUNDLE_DIR" ]]; then
  echo "未找到构建产物: ${BUNDLE_DIR}（请先运行 python scripts/fetch_upstream.py 和 python scripts/build_bundle.py）" >&2
  exit 1
fi

TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
if [[ -d "$TARGET_DIR" ]]; then
  BACKUP_DIR="${TARGET_DIR}.bak-${TIMESTAMP}"
  echo "备份现有配置: ${TARGET_DIR} -> ${BACKUP_DIR}"
  cp -R "$TARGET_DIR" "$BACKUP_DIR"
else
  mkdir -p "$TARGET_DIR"
fi

# 保护本机 installation.yaml 与 *.userdb/ 动态词库
rsync -a \
  --exclude='installation.yaml' \
  --exclude='*.userdb/' \
  --exclude='*.userdb.txt' \
  "${BUNDLE_DIR}/" "${TARGET_DIR}/"

echo "安装完成: ${TARGET_DIR}"
echo "提示：点击状态栏鼠须管图标执行【重新部署】。首次使用请复制 installation.yaml.example 为 installation.yaml 并填写唯一 installation_id 与 sync_dir。"
