#!/bin/sh
set -eu
cd "$(dirname "$0")"

# Docker Desktop may be installed without its CLI directory on PATH.
PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
export PATH

if ! command -v docker >/dev/null 2>&1; then
  echo "请先安装并打开 Docker Desktop，然后重新运行本文件。"
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "Docker 尚未就绪，请打开 Docker Desktop，等待启动完成后重试。"
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "需要 Docker Compose v2，请检查 Docker Desktop 安装。"
  exit 1
fi

docker compose -f compose.dev.yml up -d --build --wait --wait-timeout 180
echo "开发版已启动：http://127.0.0.1:5173/tasks"
open "http://127.0.0.1:5173/tasks"
