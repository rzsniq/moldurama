<p align="center">
  <img src="docs/imagens/icone.png" alt="Ícone do Moldurama" width="88">
</p>

<h1 align="center">Moldurama</h1>

<p align="center">Emoldure vídeos em lote e exporte em 9:16 com legendas em português.</p>

<p align="center">
  <a href="https://github.com/rzsniq/moldurama/releases/latest/download/Moldurama-Windows-x64.exe"><strong>Baixar para Windows 64 bits</strong></a>
  &nbsp;·&nbsp;
  <a href="https://github.com/rzsniq/moldurama/releases/tag/v1.1">Release 1.1</a>
  &nbsp;·&nbsp;
  <a href="LICENSE">Licença MIT</a>
</p>

<p align="center">
  <a href="docs/imagens/exportacao.png"><img src="docs/imagens/exportacao.png" alt="Moldurama no tema Futurista, exportando um lote de vídeos com as barras de progresso preenchidas" width="900"></a>
</p>

<p align="center"><em>Exportação em andamento com vídeos de demonstração.</em></p>

## Do enquadramento à exportação

Escolha **Um vídeo** para exportar um arquivo ou **Pasta inteira** para processar o lote completo. Se quiser um lote menor, marque **Limitar vídeos por execução**. Use a moldura de exemplo ou carregue uma própria com uma área transparente. O Moldurama exporta MP4 vertical em **1080 × 1920**, **1440 × 2560** ou **2160 × 3840**.

<table>
  <tr>
    <th width="50%">Prévia e enquadramento</th>
    <th width="50%">Fila de vídeos</th>
  </tr>
  <tr>
    <td valign="top">
      <a href="docs/imagens/previa.png"><img src="docs/imagens/previa.png" alt="Prévia de um vídeo emoldurado, ao lado dos controles de zoom e posição" width="440"></a>
    </td>
    <td valign="top">
      <a href="docs/imagens/fila.png"><img src="docs/imagens/fila.png" alt="Fila durante a exportação, com vídeos concluído, em processamento e pendente" width="440"></a>
    </td>
  </tr>
  <tr>
    <td>Gere um clipe de até cinco segundos e salve o zoom e a posição de cada vídeo.</td>
    <td>Acompanhe o andamento e repita só os vídeos com falha.</td>
  </tr>
</table>

- **Legendas** — deixe o Whisper detectar o idioma falado ou selecione um dos 100 idiomas disponíveis. Revise o texto e os tempos, ajuste fonte, cor e posição, ou salve um arquivo SRT separado.
- **Interface multilíngue** — troque o idioma no topo da janela, com 13 opções baseadas nos grupos da tabela de usuários conectados do OBDILCI, incluindo alemão, japonês e indonésio. [Resultados do OBDILCI, julho de 2025](https://www.obdilci.org/projects/main/)
- **Presets** — salve as configurações de moldura, enquadramento e legenda para reutilizar em outros lotes.
- **Nove temas** — personalize a interface e o log. No Windows 11, o tema também colore a barra de título.

## Galeria de temas

Veja os nove temas durante um lote de demonstração. Clique em uma imagem para ampliar.

<table>
  <tr>
    <td width="33%" align="center">
      <strong>Padrão</strong><br>
      <a href="docs/imagens/tema-padrao.png"><img src="docs/imagens/tema-padrao.png" alt="Moldurama exportando vídeos no tema Padrão" width="290"></a>
    </td>
    <td width="33%" align="center">
      <strong>Windows XP</strong><br>
      <a href="docs/imagens/tema-windows-xp.png"><img src="docs/imagens/tema-windows-xp.png" alt="Moldurama exportando vídeos no tema Windows XP" width="290"></a>
    </td>
    <td width="33%" align="center">
      <strong>Futurista</strong><br>
      <a href="docs/imagens/exportacao.png"><img src="docs/imagens/exportacao.png" alt="Moldurama exportando vídeos no tema Futurista" width="290"></a>
    </td>
  </tr>
  <tr>
    <td width="33%" align="center">
      <strong>Super Irmã Dora</strong><br>
      <a href="docs/imagens/tema-super-irma-dora.png"><img src="docs/imagens/tema-super-irma-dora.png" alt="Moldurama exportando vídeos no tema Super Irmã Dora" width="290"></a>
    </td>
    <td width="33%" align="center">
      <strong>Irmã Dora</strong><br>
      <a href="docs/imagens/tema-irma-dora.png"><img src="docs/imagens/tema-irma-dora.png" alt="Moldurama exportando vídeos no tema Irmã Dora" width="290"></a>
    </td>
    <td width="33%" align="center">
      <strong>Galo Cego</strong><br>
      <a href="docs/imagens/tema-galo-cego.png"><img src="docs/imagens/tema-galo-cego.png" alt="Moldurama exportando vídeos no tema Galo Cego" width="290"></a>
    </td>
  </tr>
  <tr>
    <td width="33%" align="center">
      <strong>Lula</strong><br>
      <a href="docs/imagens/tema-lula.png"><img src="docs/imagens/tema-lula.png" alt="Moldurama exportando vídeos no tema Lula" width="290"></a>
    </td>
    <td width="33%" align="center">
      <strong>Mito</strong><br>
      <a href="docs/imagens/tema-mito.png"><img src="docs/imagens/tema-mito.png" alt="Moldurama exportando vídeos no tema Mito" width="290"></a>
    </td>
    <td width="33%" align="center">
      <strong>Siqueira Jr.</strong><br>
      <a href="docs/imagens/tema-siqueira-jr.png"><img src="docs/imagens/tema-siqueira-jr.png" alt="Moldurama exportando vídeos no tema Siqueira Jr." width="290"></a>
    </td>
  </tr>
</table>

## Comece em três passos

1. [Baixe o executável para Windows 64 bits](https://github.com/rzsniq/moldurama/releases/latest/download/Moldurama-Windows-x64.exe) e abra com dois cliques. Ele já inclui Python e FFmpeg.
2. Escolha **Um vídeo** ou **Pasta inteira**, selecione a origem e escolha a moldura. Abra **Ferramentas** para conferir uma prévia, se quiser.
3. Clique em **Iniciar**. Por padrão, os MP4 ficam na subpasta **COM MOLDURA**.

O modelo Whisper é baixado na primeira vez que você gera legendas. A transcrição roda no seu computador e gera legendas no idioma falado. Depois do resumo de cada terceiro lote concluído com exportações, o app abre o Instagram do autor no navegador padrão.

Clique em **Versão**, no rodapé, para consultar as releases do GitHub. Quando houver uma versão estável mais nova, o executável do Windows baixa, verifica e instala a atualização antes de reiniciar. O link **@116matheus** abre o Instagram do autor.

## Rodar pelo código-fonte

Use Python 3.12 com Tkinter e execute na pasta do projeto.

```sh
python -m pip install -r requirements.txt
python moldura_videos.py
```

Na linha de comando, use `--arquivo` para selecionar um vídeo, `--entrada` com `--lote-completo` para processar uma pasta inteira, ou `--ajuda` para ver as opções.

<details>
<summary>Gerar o executável para Windows</summary>

Em um Windows x64 com Python 3.12, execute os comandos abaixo. O arquivo será criado na pasta `dist`.

```powershell
py -3.12 -m venv .venv-build
.\.venv-build\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv-build\Scripts\python.exe -m PyInstaller Moldurama.spec
```

</details>

## Créditos e licença

Projeto de **@116matheus**. O código, o ícone e a moldura de exemplo estão sob a [licença MIT](LICENSE). As imagens dos temas e as dependências mantêm os direitos e as licenças de seus respectivos titulares. [Instagram do autor](https://www.instagram.com/116matheus/) · [Avisos de terceiros](TERCEIROS.md)
