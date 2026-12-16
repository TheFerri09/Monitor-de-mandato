#!/usr/bin/env bash
# Gera o instalador e prepara a publicação de uma versão nova para a atualização automática.
# Uso: ./publicar.sh notas.txt      (notas.txt = novidades da versão, em texto simples)
# Depois: git add -A && git commit -m "Versão X.Y.Z" && git push
set -euo pipefail
cd "$(dirname "$0")"
NOTAS="${1:?informe o arquivo com as novidades, ex.: ./publicar.sh notas.txt}"
V=$(grep -oP '^VERSAO = "\K[^"]+' monitor.py)
# a tela sabe a própria versão: quando o programa atualiza, ela se recarrega sozinha
sed -i "s/const VERSAO_TELA=\"[^\"]*\"/const VERSAO_TELA=\"$V\"/" painel.html
./construir.sh
./construir-mac.sh
REPO=$(grep -oP '^REPO_ATUALIZACAO = "\K[^"]+' monitor.py)
mkdir -p versoes
# nomes fixos: o link de download nunca muda (o programa confere o arquivo pelo sha256)
rm -f versoes/*.exe versoes/*.zip
cp build/Instalar-Termometro-Baleia-Marussa.exe versoes/Termometro-Windows.exe
cp build/Termometro-Baleia-Marussa-Mac.zip versoes/Termometro-Mac.zip
SHA=$(sha256sum versoes/Termometro-Windows.exe | cut -d' ' -f1)
SHA_MAC=$(sha256sum versoes/Termometro-Mac.zip | cut -d' ' -f1)
python3 - "$V" "$REPO" "$SHA" "$SHA_MAC" "$NOTAS" <<'PY'
import json, sys, datetime
v, repo, sha, sha_mac, notas = sys.argv[1:]
raw = "https://raw.githubusercontent.com/%s/main/versoes/" % repo
json.dump({"versao": v, "data": datetime.date.today().isoformat(),
           "notas": open(notas, encoding="utf-8").read().strip(),
           "url": raw + "Termometro-Windows.exe", "sha256": sha,
           "mac": {"url": raw + "Termometro-Mac.zip", "sha256": sha_mac}},
          open("atualizacao.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
PY
sed -i -E "s#Versão atual: \*\*[0-9.]+\*\*#Versão atual: **$V**#" README.md
echo "atualizacao.json pronto para a versão $V. Agora faça commit e push na branch main."
