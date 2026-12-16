#!/bin/bash
# Remove o Termômetro Baleia-Marussa do Mac. As configurações (config.json) e os dados (dados/) ficam guardados.
NOME="Termômetro Baleia-Marussa"
ROTULO="com.termometro.baleiamarussa"
DEST="$(cd "$(dirname "$0")" && pwd)"
desligar() {  # pelo número que o monitor anota em dados/monitor.pid (seguro com acentos no caminho)
  local pid
  pid="$(cat "$DEST/dados/monitor.pid" 2>/dev/null || true)"
  if [ -n "$pid" ] && ps -p "$pid" -o command= 2>/dev/null | grep -q "monitor.py"; then
    kill "$pid" 2>/dev/null || true
  fi
  pkill -f "$DEST/monitor.py" 2>/dev/null || true
}
launchctl bootout "gui/$(id -u)/$ROTULO" 2>/dev/null || true
desligar
rm -f "$HOME/Library/LaunchAgents/$ROTULO.plist"
rm -rf "$HOME/Applications/$NOME.app"
rm -f "$HOME/Desktop/$NOME"
rm -rf "$DEST/python"
rm -f "$DEST/monitor.py" "$DEST/painel.html" "$DEST/LEIA-ME-MAC.txt" "$DEST/termometro.icns"
echo "$NOME removido. Configurações e dados ficaram em: $DEST"
echo "Para apagar tudo, apague essa pasta. Pode fechar esta janela."
rm -f "$DEST/Desinstalar.command"
