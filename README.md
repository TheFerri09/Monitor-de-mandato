# Monitor de mandato — Termômetro Baleia-Marussa

## ⬇️ Baixar o programa

Escolha o seu computador. Os links sempre baixam a versão mais nova. Versão atual: **2.11.0**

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
- **relatorias** em pauta e **reuniões das comissões** de que cada um faz parte;
- **comparativo** de presença, alinhamento com o partido e projetos apresentados × médias do partido, do estado e da Câmara;
- notícias das **cidades da base eleitoral**, **texto pronto** para comentar e **divisão das pautas** na equipe;
- **relatório do mês em PDF**, gerado sozinho no dia 1º;
- **emendas parlamentares** (Portal da Transparência, com chave gratuita), com **mapa** das cidades atendidas;
- **painel do dia** (o que mudou desde a última visita), **tarefas do gabinete** com prazo e **anotações** nos projetos;
- **contatos** do relator e do presidente da comissão, e aviso de projeto **parado há mais de 90 dias**;
- **datas importantes** (nacionais, campanhas do mês e datas da base) com aviso 3 dias antes;
- **frases dos discursos** prontas para as redes, **card para Instagram** e **temas da semana** com setas;
- termômetro que **aprende** com o que a equipe comenta e ignora;
- **modo apresentação** para reuniões e **senha** opcional no painel;
- **alerta de crise** (notícia negativa citando os dois, avisa até no horário de silêncio) e **nota de resposta** pronta;
- **clipping diário em PDF** às 7h e **agenda para o calendário** (.ics: Google Agenda, Outlook, celular);
- **requerimentos, indicações e pedidos de informação**, **votos por tema** e **quem mais aparece** nas notícias da base;
- **arquivo de notícias de 90 dias** com busca, **metas da semana** da equipe e **backup automático** diário com restauração;
- tema claro, escuro ou automático;
- atualização automática a cada 5 minutos.

## Instalar

Use os links de download no topo desta página.

- **Windows:** tudo fica na pasta `TERMÔMETRO DO BALEIA-MARUSSA`, na Área de Trabalho.
- **Mac:** tudo fica na pasta `TERMÔMETRO DO BALEIA-MARUSSA`, na pasta pessoal; o aplicativo aparece na Mesa e em Aplicativos.

Não precisa instalar o Python: ele vai junto.

## Como funciona a atualização automática

A cada 5 minutos (e no botão **Procurar atualização**), o programa lê o `atualizacao.json` da branch `main`
do repositório público de versões (`TheFerri09/Monitor-de-mandato-versoes`) e, se ele não responder, deste repositório.
Se a versão for mais nova que a instalada:

1. baixa o instalador indicado em `url` (Windows) ou em `mac.url` (Mac) — só aceita endereços do mesmo repositório do `atualizacao.json`;
2. confere o `sha256`; se não bater, cancela;
3. roda o instalador em modo silencioso (Windows: `/S /D=<pasta>`; Mac: `Instalar.command` com `SILENCIOSO=1`), fecha o monitor, e o instalador troca os arquivos e liga de novo;
4. se não pegar, tenta de novo depois de 30 minutos (até 6 vezes). A tela aberta no navegador se recarrega sozinha na versão nova.

`config.json` e a pasta `dados\` (temas, avisos, fotos) nunca são apagados.

## Publicar uma versão nova

1. Altere o código e aumente a versão **nos dois lugares**: `VERSAO` em `monitor.py` e `!define VERSAO` em `instalador.nsi`.
2. Escreva as novidades num arquivo de texto (por exemplo `notas.txt`, fora do repositório ou apague depois) e rode,
   no Linux ou no WSL, com `curl`, `unzip` e `makensis` instalados:

   ```bash
   ./publicar.sh notas.txt ../Monitor-de-mandato-versoes
   ```

   O segundo argumento é a pasta do clone do repositório público de versões: ele recebe os instaladores e o `atualizacao.json` com os links dele.

   Ele gera os instaladores de Windows e Mac, coloca em `versoes/` com nomes fixos (`Termometro-Windows.exe` e `Termometro-Mac.zip`, para os links de download não mudarem) e atualiza o `atualizacao.json` e a versão no topo deste README.
   O do Mac baixa o Python de `releases.astral.sh` (python-build-standalone).
3. Faça commit e push na `main` dos dois repositórios. Em cerca de 10 minutos os computadores ligados se atualizam sozinhos.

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
