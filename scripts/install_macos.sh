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
  --exclude='sync/' \
  --exclude='my_custom.dict.yaml' --exclude='custom_phrase_double.txt' --exclude='my_contacts.dict.yaml' \
  "${BUNDLE_DIR}/" "${TARGET_DIR}/"

for name in my_custom.dict.yaml custom_phrase_double.txt my_contacts.dict.yaml; do
  if [[ -f "$BUNDLE_DIR/$name" && ! -e "$TARGET_DIR/$name" ]]; then
    cp "$BUNDLE_DIR/$name" "$TARGET_DIR/$name"
  fi
done
if [[ -f "$TARGET_DIR/cloud-sync/CloudSync.command" ]]; then
  chmod +x "$TARGET_DIR/cloud-sync/CloudSync.command"
  echo "可选云词库：部署后打开 $TARGET_DIR/cloud-sync/CloudSync.command 导入服务器配置。"
fi
echo "安装完成: ${TARGET_DIR}"
echo "提示：点击状态栏鼠须管图标执行【重新部署】，保留本机自动生成的 installation.yaml。"
