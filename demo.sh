#!/usr/bin/env bash
# One command, no API key: opens the click-through demo in your browser.
# The deterministic authority layer runs in the page against the real workbook
# data, so you can try to break the order logic yourself.
set -euo pipefail
cd "$(dirname "$0")"
URL="file://$PWD/demo/index.html"
echo "Opening $URL"
case "$(uname -s)" in
  Darwin) open "$URL" ;;
  Linux)  xdg-open "$URL" >/dev/null 2>&1 || echo "Open it manually: $URL" ;;
  *)      echo "Open it manually: $URL" ;;
esac
