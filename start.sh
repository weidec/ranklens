#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"

if command -v python3 >/dev/null 2>&1; then
  exec python3 -m ranklens --open "$@"
elif command -v python >/dev/null 2>&1; then
  exec python -m ranklens --open "$@"
else
  printf '%s\n' '未找到 Python 3.10+，请先安装 Python 后再运行 ./start.sh。' >&2
  exit 1
fi
