#!/bin/zsh
set -eu
LABEL="com.medium-podcast.pipeline"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
echo "已移除排程"
