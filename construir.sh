#!/usr/bin/env bash
# Gera o instalador do Windows (Instalar-Termometro-Baleia-Marussa.exe) a partir deste repositório.
# Precisa de: bash, curl, unzip, makensis (NSIS 3) e sha256sum. Roda no Linux (ou no WSL).
set -euo pipefail
cd "$(dirname "$0")"
PY=3.12.10
B=build
mkdir -p "$B"
if [ ! -f "$B/python.$PY.nupkg" ]; then
  echo "Baixando o Python $PY para Windows (pacote oficial no NuGet)..."
  curl -fsSL -o "$B/python.$PY.nupkg" "https://api.nuget.org/v3-flatcontainer/python/$PY/python.$PY.nupkg"
fi
rm -rf "$B/pkg" "$B/runtime" "$B/app"
unzip -q "$B/python.$PY.nupkg" 'tools/*' -d "$B/pkg"
mv "$B/pkg/tools" "$B/runtime"
rm -rf "$B/pkg"
# tira o que o programa não usa (deixa o instalador com ~7 MB)
for d in include libs Lib/site-packages Lib/lib2to3 Lib/unittest Lib/venv Lib/ensurepip Lib/pydoc_data; do
  rm -rf "${B:?}/runtime/$d"
done
mkdir -p "$B/app"
cp monitor.py painel.html LEIA-ME.txt termometro.ico "$B/app/"
cp instalador.nsi termometro.ico "$B/"
V_NSI=$(grep -oP '!define VERSAO "\K[^"]+' instalador.nsi)
V_PY=$(grep -oP '^VERSAO = "\K[^"]+' monitor.py)
if [ "$V_NSI" != "$V_PY" ]; then echo "ERRO: versão diferente em instalador.nsi ($V_NSI) e monitor.py ($V_PY)"; exit 1; fi
(cd "$B" && makensis -V2 instalador.nsi)
echo
echo "Pronto: $B/Instalar-Termometro-Baleia-Marussa.exe (versão $V_PY)"
echo "sha256: $(sha256sum "$B/Instalar-Termometro-Baleia-Marussa.exe" | cut -d' ' -f1)"
