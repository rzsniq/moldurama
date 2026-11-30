# Componentes de terceiros

O executável empacota Python e componentes de terceiros. Os avisos fornecidos pelos pacotes ficam no arquivo `licencas-de-terceiros.zip` da release. As versões usadas na compilação estão em [requirements-build.txt](requirements-build.txt). O código-fonte dos pacotes Python pode ser consultado nos repositórios indicados nos metadados de cada pacote no PyPI.

## FFmpeg

O aplicativo chama como processo externo o FFmpeg 9.0.2 Essentials para Windows do pacote `imageio-ffmpeg` 0.8.2. Esse binário foi compilado pela Gyan.dev com `--enable-gpl --enable-version3` e é distribuído sob a GPLv3. A publicação original identifica a revisão exata do FFmpeg. [Publicação original](https://github.com/GyanD/codexffmpeg/releases/tag/9.0.2) · [Código-fonte do FFmpeg](https://github.com/FFmpeg/FFmpeg/tree/946fcce07b) · [Licença GPLv3](https://www.gnu.org/licenses/gpl-3.0.html)

O PyAV usa uma compilação própria das bibliotecas FFmpeg. [Código do PyAV 18.1.1 e configuração de compilação](https://github.com/PyAV-Org/PyAV/tree/v18.1.1).
