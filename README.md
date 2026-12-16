# Monitor de mandato — Termômetro Baleia-Marussa

## ⬇️ Baixar o programa

Escolha o seu computador. Os links sempre baixam a versão mais nova. Versão atual: **2.6.0**

| | Computador | Download | Como instalar |
|---|---|---|---|
| 🪟 | **Windows** | **[Baixar para Windows (.exe)](https://raw.githubusercontent.com/TheFerri09/Monitor-de-mandato/main/versoes/Termometro-Windows.exe)** | Dê dois cliques no arquivo baixado e siga o assistente. Se aparecer "O Windows protegeu o computador", clique em **Mais informações** › **Executar assim mesmo**. |
| 🍎 | **Mac** (chip Apple ou Intel) | **[Baixar para Mac (.zip)](https://raw.githubusercontent.com/TheFerri09/Monitor-de-mandato/main/versoes/Termometro-Mac.zip)** | Abra o `.zip` e dê dois cliques em **Instalar.command**. Se o Mac bloquear: **Ajustes do Sistema › Privacidade e Segurança** › **Abrir Mesmo Assim** (Macs mais antigos: botão direito › Abrir). |

> ⚠️ O arquivo `.exe` só funciona no Windows, e o `.zip` do Mac só funciona no Mac.
> Depois de instalado, o programa se atualiza sozinho nos dois.

Painel para Windows e Mac que acompanha o deputado federal **Baleia Rossi** e a deputada federal **Marussa Boldrin**:

- notícias em alta sobre os dois e os temas deles, nas abas Tudo, Imprensa, Picos, Congresso e Redes;
- termômetro de 0 a 100 de quanto cada notícia é boa para cada um comentar;
- aviso quando uma notícia tem ligação com um projeto deles;
- acompanhamento dos projetos, com aviso na hora quando um projeto anda, etapa (Apresentado → Comissões → Plenário → Senado → Sanção) e histórico;
- agenda da semana (projetos deles na pauta), resumo do dia para mandar no WhatsApp, alertas com horário de silêncio;
- acompanhamento no **Senado** quando o projeto sai da Câmara, até a sanção;
- **votações nominais** no plenário (como cada um votou), **discursos** e **participação** nas votações;
- outros parlamentares citados nas mesmas notícias;
- **relatório da semana** (imagem, texto para WhatsApp ou PDF), **modo TV** e painel de **desempenho** (pautas boas × comentadas);
- atualização automática a partir das versões publicadas neste repositório.

## Instalar

Use os links de download no topo desta página.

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

   Ele gera os instaladores de Windows e Mac, coloca em `versoes/` com nomes fixos (`Termometro-Windows.exe` e `Termometro-Mac.zip`, para os links de download não mudarem) e atualiza o `atualizacao.json` e a versão no topo deste README.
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
