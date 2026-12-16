#!/usr/bin/env bash
# Gera o instalador e prepara a publicação de uma versão nova para a atualização automática.
# Uso: ./publicar.sh notas.txt      (notas.txt = novidades da versão, em texto simples)
# Depois: git add -A && git commit -m "Versão X.Y.Z" && git push
set -euo pipefail
cd "$(dirname "$0")"
NOTAS="${1:?informe o arquivo com as novidades, ex.: ./publicar.sh notas.txt}"
./construir.sh
V=$(grep -oP '^VERSAO = "\K[^"]+' monitor.py)
REPO=$(grep -oP '^REPO_ATUALIZACAO = "\K[^"]+' monitor.py)
mkdir -p versoes
rm -f versoes/Instalar-*.exe
cp build/Instalar-Termometro-Baleia-Marussa.exe "versoes/Instalar-$V.exe"
SHA=$(sha256sum "versoes/Instalar-$V.exe" | cut -d' ' -f1)
python3 - "$V" "$REPO" "$SHA" "$NOTAS" <<'PY'
import json, sys, datetime
v, repo, sha, notas = sys.argv[1:]
json.dump({"versao": v, "data": datetime.date.today().isoformat(),
           "notas": open(notas, encoding="utf-8").read().strip(),
           "url": "https://raw.githubusercontent.com/%s/main/versoes/Instalar-%s.exe" % (repo, v),
           "sha256": sha}, open("atualizacao.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
PY
sed -i -E "s#Baixar o instalador \(versão [0-9.]+\)\]\([^)]*\)#Baixar o instalador (versão $V)](https://raw.githubusercontent.com/$REPO/main/versoes/Instalar-$V.exe)#" README.md
echo "atualizacao.json pronto para a versão $V. Agora faça commit e push na branch main."
