#!/bin/zsh
# 安裝 macOS 排程：每小時檢查一次 Medium 新文章。
# 用法：./scripts/install_launchd.sh [間隔秒數，預設 3600]
set -euo pipefail
INTERVAL="${1:-3600}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="com.medium-podcast.pipeline"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
mkdir -p "$HOME/Library/LaunchAgents" "$REPO/data"
chmod +x "$REPO/scripts/run.sh"
cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$REPO/scripts/run.sh</string></array>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>StartInterval</key><integer>$INTERVAL</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$REPO/data/launchd.out.log</string>
  <key>StandardErrorPath</key><string>$REPO/data/launchd.err.log</string>
</dict>
</plist>
PLIST
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "已安裝排程：每 $INTERVAL 秒執行一次 $REPO/scripts/run.sh"
echo "查看紀錄：tail -f $REPO/data/pipeline.log"
echo "移除排程：./scripts/uninstall_launchd.sh"
