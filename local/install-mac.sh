#!/bin/bash
# boooomlab：在這台 Mac 上安裝「每天抓酷澎原價」
# 用法：在「終端機」貼上
#   curl -fsSL https://raw.githubusercontent.com/oldmonkeyzoe/coupang-deals/main/local/install-mac.sh | bash
set -e

DIR="$HOME/boooomlab"
RAW="https://raw.githubusercontent.com/oldmonkeyzoe/coupang-deals/main/local"
PLIST="$HOME/Library/LaunchAgents/com.boooomlab.origprices.plist"

echo "== boooomlab 原價抓取：安裝 =="

# 1. Python
if ! /usr/bin/python3 -c 'print()' >/dev/null 2>&1; then
  echo "這台 Mac 還沒有 Python。接下來會跳出安裝視窗，請按「安裝」。"
  echo "裝好之後，再貼一次同一行指令。"
  xcode-select --install 2>/dev/null || true
  exit 1
fi

# 2. 下載程式
mkdir -p "$DIR"
echo "1/4 下載程式到 $DIR"
curl -fsSL "$RAW/orig_prices.py" -o "$DIR/orig_prices.py"

# 3. GitHub 權杖（只存在這台電腦，不會顯示在畫面上）
if ! grep -q '^GITHUB_TOKEN=.' "$DIR/config.txt" 2>/dev/null; then
  echo "2/4 請貼上剛剛建立的 GitHub 權杖，按 Enter（貼上時畫面不會顯示字，這是正常的）："
  read -rs TOKEN < /dev/tty
  echo
  if [ -z "$TOKEN" ]; then echo "沒有收到權杖，安裝停止。"; exit 1; fi
  umask 077
  printf 'GITHUB_TOKEN=%s\n' "$TOKEN" > "$DIR/config.txt"
  chmod 600 "$DIR/config.txt"
else
  echo "2/4 已經有權杖，沿用"
fi

# 4. 每天 08:40、12:40、20:40 自動執行（電腦睡著的話，醒來後補跑）
echo "3/4 設定每天自動執行"
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.boooomlab.origprices</string>
  <key>ProgramArguments</key>
  <array><string>/usr/bin/python3</string><string>$DIR/orig_prices.py</string></array>
  <key>StartCalendarInterval</key>
  <array>
    <dict><key>Hour</key><integer>8</integer><key>Minute</key><integer>40</integer></dict>
    <dict><key>Hour</key><integer>12</integer><key>Minute</key><integer>40</integer></dict>
    <dict><key>Hour</key><integer>20</integer><key>Minute</key><integer>40</integer></dict>
  </array>
  <key>StandardOutPath</key><string>$DIR/log.txt</string>
  <key>StandardErrorPath</key><string>$DIR/log.txt</string>
</dict>
</plist>
EOF
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"

# 5. 先跑一次測試
echo "4/4 先跑一次測試（大約 2～3 分鐘）…"
/usr/bin/python3 "$DIR/orig_prices.py" | tee -a "$DIR/log.txt"
echo
echo "== 安裝完成 =="
echo "之後每天 08:40、12:40、20:40 會自動執行，紀錄在 $DIR/log.txt"
echo "要移除：launchctl bootout gui/\$(id -u) $PLIST && rm -rf $DIR $PLIST"
