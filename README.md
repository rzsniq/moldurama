# Moldura em Lote

Coloque vídeos em uma moldura PNG e exporte em lote no formato vertical 9:16. O programa processa até 500 vídeos por execução, aceita molduras personalizadas e pode gerar legendas em português do Brasil.

## Baixar para Windows

1. [Baixe o executável para Windows 64 bits](https://github.com/rzsniq/moldura-em-lote/releases/latest/download/Moldura-em-Lote-Windows-x64.exe).
2. Abra o arquivo com dois cliques. O executável inclui o Python e o FFmpeg.
3. Escolha a pasta de entrada. Use a moldura de exemplo incluída ou selecione um PNG com uma janela transparente.
4. Clique em **Iniciar**. Por padrão, o programa salva os resultados na subpasta `COM MOLDURA`.

Para gerar legendas, marque a opção na interface. O modelo Whisper selecionado é baixado na primeira vez em que é usado. A transcrição é feita localmente.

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
.\.venv-build\Scripts\python.exe -m PyInstaller Moldura-em-Lote.spec
```

O executável estará na pasta `dist`.

## Créditos e licença

Créditos: **@116matheus**. O código do projeto e a moldura de exemplo estão sob a [licença MIT](LICENSE). As dependências mantêm suas respectivas licenças. [Avisos de terceiros](TERCEIROS.md).
