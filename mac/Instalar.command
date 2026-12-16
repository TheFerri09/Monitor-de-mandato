#!/bin/bash
# Instalador do Termômetro Baleia-Marussa para Mac.
# Dois cliques neste arquivo instalam (ou atualizam) o programa.
# A atualização automática roda este mesmo arquivo com SILENCIOSO=1 e DESTINO=<pasta instalada>.
set -euo pipefail
NOME="Termômetro Baleia-Marussa"
ROTULO="com.termometro.baleiamarussa"
AQUI="$(cd "$(dirname "$0")" && pwd)"
ARQ="$AQUI/arquivos"
DEST="${DESTINO:-$HOME/TERMÔMETRO DO BALEIA-MARUSSA}"
SIL="${SILENCIOSO:-0}"
APP="$HOME/Applications/$NOME.app"
AGENTE="$HOME/Library/LaunchAgents/$ROTULO.plist"
VERSAO="$(sed -n 's/^VERSAO = "\(.*\)"/\1/p' "$ARQ/monitor.py")"

diz() { echo "$*"; }
if [ "$SIL" != "1" ]; then
  clear || true
  diz "=================================================="
  diz "  $NOME $VERSAO — instalação para Mac"
  diz "=================================================="
  diz ""
  diz "Tudo será guardado em: $DEST"
  diz ""
fi

case "$(uname -m)" in
  arm64|aarch64) PYTGZ="$ARQ/python-arm64.tar.gz" ;;
  *)             PYTGZ="$ARQ/python-intel.tar.gz" ;;
esac
[ -f "$PYTGZ" ] || { diz "ERRO: arquivo do Python não encontrado ($PYTGZ)."; exit 1; }

desligar() {  # pelo número que o monitor anota em dados/monitor.pid (seguro com acentos no caminho)
  local pid
  pid="$(cat "$DEST/dados/monitor.pid" 2>/dev/null || true)"
  if [ -n "$pid" ] && ps -p "$pid" -o command= 2>/dev/null | grep -q "monitor.py"; then
    kill "$pid" 2>/dev/null || true
  fi
  pkill -f "$DEST/monitor.py" 2>/dev/null || true
}
diz "1/5 Desligando o monitor, se estiver ligado..."
launchctl bootout "gui/$(id -u)/$ROTULO" 2>/dev/null || true
desligar
sleep 1

diz "2/5 Copiando o programa..."
mkdir -p "$DEST/dados"
cp "$ARQ/monitor.py" "$ARQ/painel.html" "$ARQ/LEIA-ME-MAC.txt" "$ARQ/termometro.icns" "$DEST/"
cp "$AQUI/Desinstalar.command" "$DEST/Desinstalar.command"
chmod +x "$DEST/Desinstalar.command"

diz "3/5 Instalando o Python que o programa usa (não precisa instalar mais nada)..."
rm -rf "$DEST/python.novo"
mkdir -p "$DEST/python.novo"
tar -xzf "$PYTGZ" -C "$DEST/python.novo"
rm -rf "$DEST/python"
mv "$DEST/python.novo/python" "$DEST/python"
rm -rf "$DEST/python.novo"
# arquivos baixados da internet ficam marcados pelo macOS; o programa é nosso, então tira a marca
xattr -dr com.apple.quarantine "$DEST" 2>/dev/null || true
PY="$DEST/python/bin/python3"
"$PY" -c "import ssl, json, http.server" || { diz "ERRO: o Python não abriu neste Mac."; exit 1; }

diz "4/5 Criando o aplicativo \"$NOME\" (Aplicativos e Mesa)..."
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$ARQ/termometro.icns" "$APP/Contents/Resources/termometro.icns"
cat > "$APP/Contents/MacOS/termometro" <<SCRIPT
#!/bin/bash
cd "$DEST"
exec "$PY" "$DEST/monitor.py" painel
SCRIPT
chmod +x "$APP/Contents/MacOS/termometro"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
 <key>CFBundleName</key><string>$NOME</string>
 <key>CFBundleDisplayName</key><string>$NOME</string>
 <key>CFBundleIdentifier</key><string>$ROTULO.app</string>
 <key>CFBundleVersion</key><string>$VERSAO</string>
 <key>CFBundleShortVersionString</key><string>$VERSAO</string>
 <key>CFBundlePackageType</key><string>APPL</string>
 <key>CFBundleExecutable</key><string>termometro</string>
 <key>CFBundleIconFile</key><string>termometro</string>
 <key>LSUIElement</key><true/>
</dict></plist>
PLIST
xattr -dr com.apple.quarantine "$APP" 2>/dev/null || true
ln -sfn "$APP" "$HOME/Desktop/$NOME"

diz "5/5 Ligando o monitor (ele também liga sozinho quando o Mac inicia)..."
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$AGENTE" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
 <key>Label</key><string>$ROTULO</string>
 <key>ProgramArguments</key><array><string>$PY</string><string>$DEST/monitor.py</string><string>painel</string><string>--sem-navegador</string></array>
 <key>WorkingDirectory</key><string>$DEST</string>
 <key>RunAtLoad</key><true/>
 <key>AbandonProcessGroup</key><true/>
 <key>StandardOutPath</key><string>$DEST/dados/mac.log</string>
 <key>StandardErrorPath</key><string>$DEST/dados/mac.log</string>
</dict></plist>
PLIST
launchctl bootstrap "gui/$(id -u)" "$AGENTE" 2>/dev/null || launchctl load "$AGENTE" 2>/dev/null || true

if [ "$SIL" != "1" ]; then
  sleep 3
  open "http://localhost:8765/" 2>/dev/null || true
  diz ""
  diz "Pronto! O painel abriu no navegador."
  diz "Para abrir de novo, use \"$NOME\" na Mesa (Desktop) ou em Aplicativos."
  diz "A primeira verificação leva de 5 a 15 minutos."
  diz ""
  diz "Pode fechar esta janela."
fi
