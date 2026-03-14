#!/bin/bash
# カメラせどりダッシュボード 起動スクリプト
# Usage: ./start.sh [port]

PORT=${1:-8080}
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# 既存プロセスを停止
fuser -k $PORT/tcp 2>/dev/null

# conda環境で起動
source ~/anaconda3/etc/profile.d/conda.sh
conda activate camera
cd "$SCRIPT_DIR"
python3 server.py --port $PORT
