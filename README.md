# Monitor de mandato — Termômetro Baleia-Marussa

## ⬇️ [Baixar o instalador para Windows (versão 2.5.0)](https://raw.githubusercontent.com/TheFerri09/Monitor-de-mandato/main/versoes/Instalar-2.5.0.exe)

Baixe, dê dois cliques e siga o assistente. Se o Windows mostrar "O Windows protegeu o computador", clique em **Mais informações** e depois em **Executar assim mesmo**.

## ⬇️ [Baixar o instalador para Mac (versão 2.5.0)](https://raw.githubusercontent.com/TheFerri09/Monitor-de-mandato/main/versoes/Mac-2.5.0.zip)

Abra o `.zip` e dê dois cliques em **Instalar.command**. Se o Mac disser que é de "desenvolvedor não identificado": clique em OK, abra **Ajustes do Sistema › Privacidade e Segurança**, role até o fim e clique em **Abrir Mesmo Assim** (nos Macs mais antigos: botão direito em `Instalar.command` › Abrir). Funciona em Macs com chip Apple e com Intel.

Painel para Windows e Mac que acompanha o deputado federal **Baleia Rossi** e a deputada federal **Marussa Boldrin**:

- notícias em alta sobre os dois e os temas deles, nas abas Tudo, Imprensa, Picos, Congresso e Redes;
- termômetro de 0 a 100 de quanto cada notícia é boa para cada um comentar;
- aviso quando uma notícia tem ligação com um projeto deles;
- acompanhamento dos projetos, com aviso na hora quando um projeto anda, etapa (Apresentado → Comissões → Plenário → Senado → Sanção) e histórico;
- agenda da semana (projetos deles na pauta), resumo do dia para mandar no WhatsApp, alertas com horário de silêncio;
- atualização automática a partir das versões publicadas neste repositório.

## Instalar

Use os links de download no topo desta página (ou abra a pasta [`versoes`](versoes)).

- **Windows:** tudo fica na pasta `TERMÔMETRO DO BALEIA-MARUSSA`, na Área de Trabalho.
- **Mac:** tudo fica na pasta `TERMÔMETRO DO BALEIA-MARUSSA`, na pasta pessoal; o aplicativo aparece na Mesa e em Aplicativos.

Não precisa instalar o Python: ele vai junto.

## Como funciona a atualização automática

A cada 6 horas (e no botão **Procurar atualização**), o programa lê o arquivo [`atualizacao.json`](atualizacao.json)
da branch `main` deste repositório. Se a versão dele for mais nova que a instalada:

1. baixa o instalador indicado em `url` (Windows) ou em `mac.url` (Mac) — só aceita endereços deste repositório;
2. confere o `sha256`; se não bater, cancela;
3. roda o instalador em modo silencioso (Windows: `/S /D=<pasta>`; Mac: `Instalar.command` com `SILENCIOSO=1`), que desliga o monitor, troca os arquivos e liga de novo.

`config.json` e a pasta `dados\` (temas, avisos, fotos) nunca são apagados.

## Publicar uma versão nova

1. Altere o código e aumente a versão **nos dois lugares**: `VERSAO` em `monitor.py` e `!define VERSAO` em `instalador.nsi`.
2. Escreva as novidades num arquivo de texto (por exemplo `notas.txt`, fora do repositório ou apague depois) e rode,
   no Linux ou no WSL, com `curl`, `unzip` e `makensis` instalados:

   ```bash
   ./publicar.sh notas.txt
   ```

   Ele gera os instaladores de Windows e Mac, coloca em `versoes/` (apagando os anteriores) e atualiza o `atualizacao.json`.
   O do Mac baixa o Python de `releases.astral.sh` (python-build-standalone).
3. Faça commit e push na `main`. Em até 6 horas os computadores instalados se atualizam sozinhos.

Para só gerar o instalador, sem publicar: `./construir.sh`.

## Arquivos

| Arquivo | O que é |
|---|---|
| `monitor.py` | o programa (só biblioteca padrão do Python): busca projetos na Câmara, notícias e serve o painel em `localhost:8765` |
| `painel.html` | a tela |
| `instalador.nsi` | script do instalador (NSIS) |
| `construir.sh` | gera o instalador com o Python 3.12 oficial para Windows |
| `construir-mac.sh` | gera o instalador do Mac (`.zip` com `Instalar.command` e o Python para chip Apple e Intel) |
| `mac/` | instalador, desinstalador, LEIA-ME e ícone do Mac |
| `publicar.sh` | gera o instalador e prepara `versoes/` e `atualizacao.json` |
| `atualizacao.json` | a versão mais nova publicada (lida pelo programa instalado) |
| `versoes/` | os instaladores da versão mais nova (Windows e Mac) |
| `LEIA-ME.txt` | instruções que vão junto na pasta instalada |
| `termometro.ico` | ícone |
