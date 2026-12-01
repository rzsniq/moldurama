# Moldurama

Coloque vídeos em uma moldura PNG e exporte em lote no formato vertical 9:16. O programa processa até 500 vídeos por execução, aceita molduras personalizadas e pode gerar legendas em português do Brasil.

## Baixar para Windows

1. [Baixe o executável para Windows 64 bits](https://github.com/rzsniq/moldurama/releases/latest/download/Moldurama-Windows-x64.exe).
2. Abra o arquivo com dois cliques. O executável inclui o Python e o FFmpeg.
3. Escolha a pasta de entrada. Use a moldura de exemplo incluída ou selecione um PNG com uma janela transparente.
4. Clique em **Iniciar**. Por padrão, o programa salva os resultados na subpasta `COM MOLDURA`.

Para gerar legendas, marque a opção na interface. O modelo Whisper selecionado é baixado na primeira vez em que é usado. A transcrição é feita localmente.

Use o seletor **Tema** no topo para mudar a aparência do aplicativo. No Windows 11, o tema também colore a barra de título. A escolha é lembrada na próxima abertura. A moldura do vídeo é escolhida no campo **Moldura (PNG)**.

A cada três lotes concluídos com pelo menos um vídeo exportado, o aplicativo abre o Instagram do autor no navegador padrão. Lotes cancelados ou sem exportações ficam fora da contagem.

## Menu Ferramentas

- **Prévia e ajuste de posição e zoom** gera um clipe de até cinco segundos e permite salvar o enquadramento de cada vídeo.
- **Presets** guarda e recupera configurações de exportação e legenda.
- **Editor de legendas** permite gerar uma transcrição, editar o texto e os tempos no formato SRT e ajustar a fonte, cor e posição da legenda gravada no vídeo.
- **Fila de vídeos** acompanha o status durante o lote e permite repetir apenas os vídeos com falha.
- **Exportar também em SRT** salva um arquivo de legenda ao lado do MP4 quando houver trechos disponíveis.

## Rodar pelo código-fonte

Use Python 3.12 com Tkinter. Na pasta do projeto, execute:

```sh
python -m pip install -r requirements.txt
python moldura_videos.py
```

Na linha de comando, use `python moldura_videos.py --ajuda` para ver as opções.

## Gerar o executável

Em um Windows x64 com Python 3.12, execute:

```powershell
py -3.12 -m venv .venv-build
.\.venv-build\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv-build\Scripts\python.exe -m PyInstaller Moldurama.spec
```

O executável estará na pasta `dist`.

## Créditos e licença

Créditos: **@116matheus**. O código do projeto, o ícone do aplicativo e a moldura de exemplo estão sob a [licença MIT](LICENSE). As imagens dos temas e as dependências mantêm os direitos e as licenças de seus respectivos titulares. [Avisos de terceiros](TERCEIROS.md).
