Unicode true
SetCompressor /SOLID lzma
!include "MUI2.nsh"

!define NOME "Termômetro Baleia-Marussa"
!define VERSAO "2.11.0"

Name "${NOME}"
OutFile "Instalar-Termometro-Baleia-Marussa.exe"
InstallDir "$DESKTOP\TERMÔMETRO DO BALEIA-MARUSSA"
RequestExecutionLevel user
BrandingText "${NOME} ${VERSAO}"
VIProductVersion "2.11.0.0"
VIAddVersionKey "ProductName" "${NOME}"
VIAddVersionKey "FileDescription" "Instalador do ${NOME}"
VIAddVersionKey "FileVersion" "${VERSAO}"

!define MUI_ICON "termometro.ico"
!define MUI_UNICON "termometro.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Bem-vindo ao ${NOME}"
!define MUI_WELCOMEPAGE_TEXT "Este assistente vai instalar o painel que acompanha os projetos do Baleia Rossi e da Marussa Boldrin, as notícias em alta e o termômetro de quanto cada notícia é boa para eles comentarem.$\r$\n$\r$\nNão é preciso instalar mais nada: tudo o que o programa precisa já vem junto.$\r$\n$\r$\nClique em Avançar para continuar."
!define MUI_DIRECTORYPAGE_TEXT_TOP "Tudo será guardado nesta pasta: o programa, as configurações, os dados e as fotos."
!define MUI_FINISHPAGE_TITLE "Pronto!"
!define MUI_FINISHPAGE_TEXT "O ${NOME} foi instalado.$\r$\n$\r$\nUse o atalho na Área de Trabalho para abrir a tela. O monitor também liga sozinho quando o Windows iniciar.$\r$\n$\r$\nDica: em Configurações, informe os temas de cada deputado."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Abrir o ${NOME} agora"
!define MUI_FINISHPAGE_RUN_FUNCTION Abrir

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "PortugueseBR"

; Desliga um monitor que já esteja rodando desta pasta (para poder atualizar os arquivos)
!macro Desligar
  nsExec::Exec `powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | Where-Object { $$_.CommandLine -like '*monitor.py*' -and $$_.ExecutablePath -like '$INSTDIR\python\*' } | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force }"`
  Pop $0
  Sleep 800
!macroend

Function Abrir
  Exec '"$INSTDIR\python\pythonw.exe" "$INSTDIR\monitor.py" painel'
FunctionEnd

Section "Instalar"
  !insertmacro Desligar
  SetOutPath "$INSTDIR"
  File "app\monitor.py"
  File "app\painel.html"
  File "app\LEIA-ME.txt"
  File "app\termometro.ico"
  SetOutPath "$INSTDIR\python"
  File /r "runtime\*.*"
  CreateDirectory "$INSTDIR\dados"
  SetOutPath "$INSTDIR"

  CreateShortcut "$DESKTOP\${NOME}.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\monitor.py" painel' "$INSTDIR\termometro.ico" 0 SW_SHOWNORMAL "" "Abrir o painel"
  CreateShortcut "$SMSTARTUP\${NOME}.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\monitor.py" painel --sem-navegador' "$INSTDIR\termometro.ico" 0 SW_SHOWMINIMIZED
  CreateDirectory "$SMPROGRAMS\${NOME}"
  CreateShortcut "$SMPROGRAMS\${NOME}\${NOME}.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\monitor.py" painel' "$INSTDIR\termometro.ico" 0
  CreateShortcut "$SMPROGRAMS\${NOME}\Desinstalar.lnk" "$INSTDIR\Desinstalar.exe"

  WriteUninstaller "$INSTDIR\Desinstalar.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TermometroBaleiaMarussa" "DisplayName" "${NOME}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TermometroBaleiaMarussa" "DisplayVersion" "${VERSAO}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TermometroBaleiaMarussa" "DisplayIcon" "$INSTDIR\termometro.ico"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TermometroBaleiaMarussa" "UninstallString" '"$INSTDIR\Desinstalar.exe"'
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TermometroBaleiaMarussa" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TermometroBaleiaMarussa" "NoRepair" 1

  ; já deixa o monitor ligado em segundo plano
  Exec '"$INSTDIR\python\pythonw.exe" "$INSTDIR\monitor.py" painel --sem-navegador'
SectionEnd

Section "Uninstall"
  !insertmacro Desligar
  Delete "$DESKTOP\${NOME}.lnk"
  Delete "$SMSTARTUP\${NOME}.lnk"
  Delete "$SMPROGRAMS\${NOME}\${NOME}.lnk"
  Delete "$SMPROGRAMS\${NOME}\Desinstalar.lnk"
  RMDir "$SMPROGRAMS\${NOME}"
  ; apaga só os arquivos do programa; config.json e dados\ ficam guardados
  RMDir /r "$INSTDIR\python"
  Delete "$INSTDIR\monitor.py"
  Delete "$INSTDIR\painel.html"
  Delete "$INSTDIR\LEIA-ME.txt"
  Delete "$INSTDIR\termometro.ico"
  Delete "$INSTDIR\Desinstalar.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TermometroBaleiaMarussa"
SectionEnd
