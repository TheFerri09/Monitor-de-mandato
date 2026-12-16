# Monitor de mandato — Termômetro Baleia-Marussa

Painel para Windows que acompanha o deputado federal **Baleia Rossi** e a deputada federal **Marussa Boldrin**:

- notícias em alta sobre os dois e os temas deles, nas abas Tudo, Imprensa, Picos, Congresso e Redes;
- termômetro de 0 a 100 de quanto cada notícia é boa para cada um comentar;
- aviso quando uma notícia tem ligação com um projeto deles;
- acompanhamento dos projetos, com aviso na hora quando um projeto anda, etapa (Apresentado → Comissões → Plenário → Senado → Sanção) e histórico;
- agenda da semana (projetos deles na pauta), resumo do dia para mandar no WhatsApp, alertas com horário de silêncio;
- atualização automática a partir das versões publicadas neste repositório.

## Instalar

Baixe `Instalar-Termometro-Baleia-Marussa.exe` na [última versão](https://github.com/TheFerri09/Monitor-de-mandato/releases/latest) e dê dois cliques.
Tudo fica na pasta `TERMÔMETRO DO BALEIA-MARUSSA`, na Área de Trabalho. Não precisa instalar o Python: ele vai junto.

## Como funciona a atualização automática

A cada 6 horas (e no botão **Procurar atualização**), o programa lê a última versão publicada em
`https://api.github.com/repos/TheFerri09/Monitor-de-mandato/releases/latest`. Se a versão for mais nova que a instalada:

1. baixa o `.exe` anexado à versão;
2. confere o SHA-256 com o que está escrito na descrição da versão (linha `sha256: ...`); se não bater, cancela;
3. roda o instalador em modo silencioso (`/S /D=<pasta>`), que desliga o monitor, troca os arquivos e liga de novo.

`config.json` e a pasta `dados\` (temas, avisos, fotos) nunca são apagados.

## Publicar uma versão nova

1. Altere o código e aumente a versão **nos dois lugares**: `VERSAO` em `monitor.py` e `!define VERSAO` em `instalador.nsi`.
2. Gere o instalador (Linux ou WSL, com `curl`, `unzip` e `makensis`):

   ```bash
   ./construir.sh
   ```

   O script mostra o caminho do `.exe` e o `sha256`.
3. Crie a versão no GitHub com a tag `vX.Y.Z`, anexe o `.exe` e escreva na descrição as novidades e a linha `sha256: <valor>`:

   ```bash
   gh release create v2.4.0 build/Instalar-Termometro-Baleia-Marussa.exe --title "Versão 2.4.0" --notes-file notas.md
   ```

Sem a linha `sha256:` ou sem o `.exe` anexado, o programa ignora a versão.

## Arquivos

| Arquivo | O que é |
|---|---|
| `monitor.py` | o programa (só biblioteca padrão do Python): busca projetos na Câmara, notícias e serve o painel em `localhost:8765` |
| `painel.html` | a tela |
| `instalador.nsi` | script do instalador (NSIS) |
| `construir.sh` | gera o instalador com o Python 3.12 oficial para Windows |
| `LEIA-ME.txt` | instruções que vão junto na pasta instalada |
| `termometro.ico` | ícone |
