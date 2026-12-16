#!/usr/bin/env bash
# Gera o instalador e prepara a publicação de uma versão nova para a atualização automática.
# Uso: ./publicar.sh notas.txt      (notas.txt = novidades da versão, em texto simples)
# Depois: git add -A && git commit -m "Versão X.Y.Z" && git push
set -euo pipefail
cd "$(dirname "$0")"
NOTAS="${1:?informe o arquivo com as novidades, ex.: ./publicar.sh notas.txt}"
./construir.sh
./construir-mac.sh
V=$(grep -oP '^VERSAO = "\K[^"]+' monitor.py)
REPO=$(grep -oP '^REPO_ATUALIZACAO = "\K[^"]+' monitor.py)
mkdir -p versoes
rm -f versoes/Instalar-*.exe versoes/Mac-*.zip
cp build/Instalar-Termometro-Baleia-Marussa.exe "versoes/Instalar-$V.exe"
cp build/Termometro-Baleia-Marussa-Mac.zip "versoes/Mac-$V.zip"
SHA=$(sha256sum "versoes/Instalar-$V.exe" | cut -d' ' -f1)
SHA_MAC=$(sha256sum "versoes/Mac-$V.zip" | cut -d' ' -f1)
python3 - "$V" "$REPO" "$SHA" "$SHA_MAC" "$NOTAS" <<'PY'
import json, sys, datetime
v, repo, sha, sha_mac, notas = sys.argv[1:]
raw = "https://raw.githubusercontent.com/%s/main/versoes/" % repo
json.dump({"versao": v, "data": datetime.date.today().isoformat(),
           "notas": open(notas, encoding="utf-8").read().strip(),
           "url": raw + "Instalar-%s.exe" % v, "sha256": sha,
           "mac": {"url": raw + "Mac-%s.zip" % v, "sha256": sha_mac}},
          open("atualizacao.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
PY
sed -i -E "s#Baixar o instalador para Windows \(versão [0-9.]+\)\]\([^)]*\)#Baixar o instalador para Windows (versão $V)](https://raw.githubusercontent.com/$REPO/main/versoes/Instalar-$V.exe)#" README.md
sed -i -E "s#Baixar o instalador para Mac \(versão [0-9.]+\)\]\([^)]*\)#Baixar o instalador para Mac (versão $V)](https://raw.githubusercontent.com/$REPO/main/versoes/Mac-$V.zip)#" README.md
echo "atualizacao.json pronto para a versão $V. Agora faça commit e push na branch main."
