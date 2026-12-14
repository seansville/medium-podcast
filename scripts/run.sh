#!/bin/zsh
# launchd 每小時呼叫這支腳本。也可以手動執行測試。
set -u
cd "$(dirname "$0")/.."
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
# 先刷新 NotebookLM 登入 cookie，避免過期；失敗不擋流程，pipeline 會再回報
uv run notebooklm auth refresh --quiet >/dev/null 2>&1 || true
exec uv run medium-podcast run "$@"
