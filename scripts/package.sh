#!/bin/sh
# Builds out/prism-deck.zip, which Decky can install from a file.
set -eu
cd "$(dirname "$0")/.."
rm -rf out && mkdir -p out/prism-deck/dist
cp dist/index.js out/prism-deck/dist/
cp main.py plugin.json package.json LICENSE README.md out/prism-deck/
cp -R py_modules out/prism-deck/
find out -name __pycache__ -type d -prune -exec rm -rf {} +
(cd out && zip -qr prism-deck.zip prism-deck)
echo "out/prism-deck.zip"
