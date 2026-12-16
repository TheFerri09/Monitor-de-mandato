#!/usr/bin/env bash
# Gera o instalador do Mac (build/Termometro-Baleia-Marussa-Mac.zip) a partir deste repositório.
# Leva o Python 3.12 independente (python-build-standalone) para chip Apple e para Intel.
# Precisa de: bash, curl, tar, zip, python3 e sha256sum. Roda no Linux (ou no WSL / Mac).
set -euo pipefail
cd "$(dirname "$0")"
PY=3.12.13
TAG=20260718
BASE_URL="https://releases.astral.sh/github/python-build-standalone/releases/download/$TAG"
B=build
DL="$B/mac-dl"
mkdir -p "$DL"
baixar() {  # $1 = arquitetura no nome do arquivo, $2 = nome curto
  local f="$DL/python-$2-original.tar.gz"
  if [ ! -f "$f" ]; then
    echo "Baixando o Python $PY para Mac ($2)..."
    curl -fsSL -o "$f.tmp" "$BASE_URL/cpython-$PY%2B$TAG-$1-install_only_stripped.tar.gz"
    mv "$f.tmp" "$f"
  fi
  # tira o que o programa não usa
  local t="$DL/tmp-$2"
  rm -rf "$t" && mkdir -p "$t"
  tar -xzf "$f" -C "$t"
  local L="$t/python/lib/python3.12"
  rm -rf "$t/python/include" "$t/python/share" "$t"/python/lib/tcl* "$t"/python/lib/tk* "$t"/python/lib/itcl* "$t"/python/lib/libtcl* "$t"/python/lib/libtk* "$t"/python/lib/thread* \
         "$L/test" "$L/idlelib" "$L/tkinter" "$L/turtledemo" "$L/ensurepip" "$L/lib2to3" "$L/venv" \
         "$L/site-packages"/pip* "$L"/lib-dynload/_tkinter*
  find "$t" -name "__pycache__" -type d -prune -exec rm -rf {} +
  tar -czf "$DL/python-$2.tar.gz" -C "$t" python
  rm -rf "$t"
}
baixar aarch64-apple-darwin arm64
baixar x86_64-apple-darwin intel

V=$(grep -oP '^VERSAO = "\K[^"]+' monitor.py)
PASTA="$B/mac/Termometro-Baleia-Marussa-Mac"
rm -rf "$B/mac" && mkdir -p "$PASTA/arquivos"
cp mac/Instalar.command mac/Desinstalar.command mac/LEIA-ME-MAC.txt "$PASTA/"
cp monitor.py painel.html mac/LEIA-ME-MAC.txt mac/termometro.icns "$PASTA/arquivos/"
cp "$DL/python-arm64.tar.gz" "$DL/python-intel.tar.gz" "$PASTA/arquivos/"
chmod +x "$PASTA/Instalar.command" "$PASTA/Desinstalar.command"
rm -f "$B/Termometro-Baleia-Marussa-Mac.zip"
(cd "$B/mac" && zip -qry ../Termometro-Baleia-Marussa-Mac.zip Termometro-Baleia-Marussa-Mac)
echo
echo "Pronto: $B/Termometro-Baleia-Marussa-Mac.zip (versão $V, $(du -h "$B/Termometro-Baleia-Marussa-Mac.zip" | cut -f1))"
echo "sha256: $(sha256sum "$B/Termometro-Baleia-Marussa-Mac.zip" | cut -d' ' -f1)"
