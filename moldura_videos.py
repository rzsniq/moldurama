#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MOLDURA EM LOTE
===============
Coloca videos dentro da area transparente/branca de uma moldura (formato
YouTube Shorts 9:16), em lote (ate 500 por execucao), sem perder qualidade,
com legenda automatica opcional em portugues do Brasil.

Funciona em Windows, macOS e Linux (Python 3.9+ e FFmpeg).

  Sem argumentos  -> abre a janela do programa.
  Com argumentos  -> roda direto no terminal (veja --ajuda).

Exemplo:
  python moldura_videos.py --entrada "C:\\Meus Videos" --legenda --limite 500
"""
from __future__ import annotations

import argparse
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Tuple

VERSAO = "1.1"
PASTA_PADRAO = str(Path.home() / "Videos")
NOME_PASTA_SAIDA = "COM MOLDURA"
EXTENSOES = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".3gp",
             ".mts", ".m2ts", ".mpg", ".mpeg", ".wmv", ".flv"}
LIMITE_MAXIMO = 500
AQUI = Path(__file__).resolve().parent

# crf = qualidade do x264 (menor = melhor); cq = equivalente nas placas de video
QUALIDADES = {
    "maxima": {"crf": 12, "preset": "slow", "cq": 14},
    "alta": {"crf": 15, "preset": "medium", "cq": 17},
    "rapida": {"crf": 19, "preset": "veryfast", "cq": 21},
}

# Codificadores de placa de video (testados na hora; se nao funcionar, usa CPU)
GPU_ENCODERS = [
    ("h264_nvenc", ["-c:v", "h264_nvenc", "-preset", "p6", "-tune", "hq", "-rc", "vbr",
                    "-cq", "{cq}", "-b:v", "0", "-profile:v", "high"]),
    ("h264_amf", ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp",
                  "-qp_i", "{cq}", "-qp_p", "{cq}", "-qp_b", "{cq2}"]),
    ("h264_qsv", ["-c:v", "h264_qsv", "-global_quality", "{cq}", "-preset", "slow"]),
    ("h264_videotoolbox", ["-c:v", "h264_videotoolbox", "-q:v", "70"]),
]

Log = Callable[[str], None]


class ErroFatal(RuntimeError):
    """Erro que deve parar o lote inteiro (ex.: componente da legenda nao instalado)."""


# --------------------------------------------------------------------------
# Configuracao
# --------------------------------------------------------------------------
@dataclass
class Config:
    entrada: str = PASTA_PADRAO
    saida: str = ""
    moldura: str = str(AQUI / "moldura.png")
    limite: int = LIMITE_MAXIMO
    largura: int = 1080            # 1080 -> 1080x1920 | 1440 -> 1440x2560 | 2160 -> 2160x3840
    modo: str = "auto"             # auto | preencher (corta) | ajustar (video inteiro, fundo desfocado)
    qualidade: str = "alta"        # maxima | alta | rapida
    legenda: bool = False
    modelo: str = "small"          # modelo do Whisper: tiny/base/small/medium/large-v3
    gpu: bool = False
    subpastas: bool = False
    sobrescrever: bool = False     # o mesmo que existentes="refazer"
    existentes: str = "perguntar"  # videos ja editados: perguntar | pular | refazer


@dataclass
class Resumo:
    ok: int = 0
    falhas: List[Tuple[str, str]] = field(default_factory=list)
    puladas: int = 0
    restantes: int = 0
    cancelado: bool = False
    segundos: float = 0.0
    saida: str = ""


def _kw() -> dict:
    """Evita abrir janelinhas pretas no Windows."""
    kw = {"stdin": subprocess.DEVNULL}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    return kw


def _rodar(args: list, timeout: int = 120):
    try:
        return subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, **_kw())
    except Exception:
        return None


# --------------------------------------------------------------------------
# FFmpeg
# --------------------------------------------------------------------------
def candidatos_ffmpeg() -> List[str]:
    exe = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    lista: List[str] = []
    for c in (AQUI / exe, AQUI / "ffmpeg" / exe, AQUI / "ffmpeg" / "bin" / exe):
        if c.is_file():
            lista.append(str(c))
    p = shutil.which("ffmpeg")
    if p and p not in lista:
        lista.append(p)
    try:
        import imageio_ffmpeg  # type: ignore
        p = imageio_ffmpeg.get_ffmpeg_exe()
        if p and p not in lista:
            lista.append(p)
    except Exception:
        pass
    return lista


def capacidades(ff: str) -> dict:
    caps = {"x264": False, "ass": False, "zscale": False, "fps_mode": False, "versao": "?"}
    r = _rodar([ff, "-hide_banner", "-version"])
    if r and r.stdout:
        m = re.search(r"version\s+(\S+)", r.stdout)
        if m:
            caps["versao"] = m.group(1)
    r = _rodar([ff, "-hide_banner", "-filters"])
    if r and r.stdout:
        caps["ass"] = bool(re.search(r"^\s*\S+\s+ass\s", r.stdout, re.M))
        caps["zscale"] = bool(re.search(r"^\s*\S+\s+zscale\s", r.stdout, re.M))
    r = _rodar([ff, "-hide_banner", "-encoders"])
    if r and r.stdout:
        caps["x264"] = "libx264" in r.stdout
    r = _rodar([ff, "-hide_banner", "-h", "full"])
    if r and r.stdout:
        caps["fps_mode"] = "-fps_mode" in r.stdout
    return caps


def escolher_ffmpeg(precisa_legenda: bool) -> Tuple[str, dict]:
    cands = candidatos_ffmpeg()
    if not cands:
        raise RuntimeError(
            "FFmpeg nao encontrado. Use o arquivo Iniciar_Windows.bat (ele instala tudo) "
            "ou instale o FFmpeg e coloque no PATH.")
    melhor = None
    for c in cands:
        caps = capacidades(c)
        if not caps["x264"]:
            continue
        if precisa_legenda and not caps["ass"]:
            melhor = melhor or (c, caps)
            continue
        return c, caps
    if melhor:
        raise RuntimeError(
            "Esse FFmpeg nao tem suporte a legendas (filtro 'ass'). Instale uma versao "
            "completa (no Windows: winget install Gyan.FFmpeg) ou rode sem legenda.")
    raise RuntimeError("O FFmpeg encontrado nao tem o codificador H.264 (libx264). "
                       "Instale uma versao completa do FFmpeg.")


def detectar_gpu(ff: str, caps: dict, log: Log):
    """Devolve (nome, argumentos) do primeiro codificador de GPU que funciona, ou None."""
    r = _rodar([ff, "-hide_banner", "-encoders"])
    texto = r.stdout if r and r.stdout else ""
    for nome, args in GPU_ENCODERS:
        if nome not in texto:
            continue
        t = _rodar([ff, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                    "color=c=black:s=640x360:d=0.3", "-c:v", nome, "-f", "null", "-"], timeout=60)
        if t and t.returncode == 0:
            log(f"Placa de video detectada: usando {nome}.")
            return nome, args
    log("Nenhuma placa de video compativel encontrada: usando o processador (melhor qualidade).")
    return None


@dataclass
class Info:
    duracao: float = 0.0
    largura: int = 0
    altura: int = 0
    fps: float = 0.0
    tem_audio: bool = False
    audio_codec: str = ""
    rotacao: int = 0
    hdr: bool = False
    matriz601: bool = False


def sondar(ff: str, caminho: Path) -> Info:
    """Le informacoes do video usando o proprio ffmpeg (nao precisa do ffprobe)."""
    info = Info()
    r = _rodar([ff, "-hide_banner", "-i", str(caminho)], timeout=60)
    txt = (r.stderr if r else "") or ""
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", txt)
    if m:
        info.duracao = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    for linha in txt.splitlines():
        if "Stream #" not in linha:
            continue
        if " Video:" in linha and "attached pic" not in linha and info.largura == 0:
            cores = re.search(r"\b(?:yuv|gbr|nv12|p010)\w*\(([^)]*)\)", linha)
            c = cores.group(1) if cores else ""
            info.hdr = ("arib-std-b67" in c) or ("smpte2084" in c)
            info.matriz601 = ("smpte170m" in c) or ("bt470bg" in c)
            limpa = re.sub(r"\([^)]*\)", "", linha)
            d = re.search(r"\b(\d{2,5})x(\d{2,5})\b", limpa)
            if d:
                info.largura, info.altura = int(d.group(1)), int(d.group(2))
            f = re.search(r"([\d.]+)\s*fps", linha)
            if f:
                try:
                    info.fps = float(f.group(1))
                except ValueError:
                    pass
        elif " Audio:" in linha and not info.tem_audio:
            info.tem_audio = True
            a = re.search(r"Audio:\s*([\w\-]+)", linha)
            info.audio_codec = a.group(1).lower() if a else ""
    rot = re.search(r"rotation of (-?[\d.]+) degrees", txt) or re.search(r"rotate\s*:\s*(-?\d+)", txt)
    if rot:
        try:
            info.rotacao = int(round(float(rot.group(1)))) % 360
        except ValueError:
            pass
    return info


def modo_efetivo(modo: str, info: Info) -> str:
    """auto: videos em pe (9:16, 3:4...) preenchem a janela; deitados/quadrados aparecem inteiros."""
    if modo != "auto":
        return modo
    w, h = info.largura, info.altura
    if info.rotacao in (90, 270):
        w, h = h, w
    return "preencher" if h > 0 and w / h <= 0.80 else "ajustar"


# --------------------------------------------------------------------------
# Moldura
# --------------------------------------------------------------------------
@dataclass
class Moldura:
    png: Path
    W: int
    H: int
    jx: int   # janela (area onde aparece o video)
    jy: int
    jw: int
    jh: int
    bx: int   # caixa do video = janela + pequena sobra, fica POR BAIXO da moldura
    by: int
    bw: int
    bh: int


def _corrida(linha, centro: int) -> Tuple[int, int]:
    n = len(linha)
    a = centro
    while a > 0 and linha[a - 1]:
        a -= 1
    b = centro
    while b < n - 1 and linha[b + 1]:
        b += 1
    return a, b


def preparar_moldura(caminho: Path, largura: int, pasta: Path, log: Log) -> Moldura:
    """Redimensiona a moldura para 9:16 e descobre onde fica a janela do meio.

    Se a moldura tem um buraco transparente (como a sua), ele e usado direto.
    Se a janela for apenas branca (sem transparencia), o programa a detecta e
    'fura' sozinho, mantendo os cantos arredondados.
    """
    from PIL import Image, ImageFilter
    import numpy as np

    if not caminho.is_file():
        raise FileNotFoundError(f"Moldura nao encontrada: {caminho}")
    W = largura - largura % 2
    H = round(W * 16 / 9)
    H -= H % 2
    im = Image.open(caminho).convert("RGBA")
    if abs(im.width / im.height - 9 / 16) > 0.02:
        log(f"AVISO: a moldura nao e 9:16 ({im.width}x{im.height}); sera esticada para {W}x{H}.")
    im = im.resize((W, H), Image.LANCZOS)   # o Pillow trata o alfa corretamente
    arr = np.array(im)
    alfa = arr[..., 3]
    cy, cx = H // 2, W // 2

    furo = alfa < 128
    if furo[cy, cx]:
        x0, x1 = _corrida(furo[cy], cx)
        y0, y1 = _corrida(furo[:, cx], cy)
    else:
        # Sem transparencia: procura a janela branca no centro da imagem
        branco = (arr[..., :3].min(axis=2) >= 240) & (alfa >= 128)
        if not branco[cy, cx]:
            raise ValueError("Nao encontrei a janela do meio da moldura (area transparente ou branca).")
        x0, x1 = _corrida(branco[cy], cx)
        y0, y1 = _corrida(branco[:, cx], cy)
        sub = branco[y0:y1 + 1, x0:x1 + 1]
        idx = np.arange(sub.shape[1])[None, :]
        primeiro = sub.argmax(axis=1)[:, None]
        ultimo = (sub.shape[1] - 1 - sub[:, ::-1].argmax(axis=1))[:, None]
        tem = sub.any(axis=1)[:, None]
        preenche = (idx >= primeiro) & (idx <= ultimo) & tem
        mascara = np.zeros((H, W), dtype=np.uint8)
        mascara[y0:y1 + 1, x0:x1 + 1] = preenche.astype(np.uint8) * 255
        m = Image.fromarray(mascara).filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(0.8))
        novo = np.minimum(alfa, 255 - np.array(m)).astype(np.uint8)
        arr[..., 3] = novo
        im = Image.fromarray(arr, "RGBA")
        log("Moldura sem transparencia: a janela branca foi detectada e recortada automaticamente.")

    jw, jh = x1 - x0 + 1, y1 - y0 + 1
    if jw < W * 0.3 or jh < H * 0.3:
        raise ValueError("A janela encontrada na moldura e pequena demais; confira o arquivo da moldura.")

    sobra = max(4, W // 180)
    bx, by = max(0, x0 - sobra), max(0, y0 - sobra)
    bx -= bx % 2
    by -= by % 2
    bx2, by2 = min(W, x1 + 1 + sobra), min(H, y1 + 1 + sobra)
    bw, bh = bx2 - bx, by2 - by
    bw -= bw % 2
    bh -= bh % 2

    pasta.mkdir(parents=True, exist_ok=True)
    png = pasta / f"moldura_{W}x{H}.png"
    im.save(png)
    log(f"Moldura pronta: {W}x{H}, janela do video {jw}x{jh} (posicao {x0},{y0}).")
    return Moldura(png, W, H, x0, y0, jw, jh, bx, by, bw, bh)


# --------------------------------------------------------------------------
# Legendas
# --------------------------------------------------------------------------
Palavra = Tuple[float, float, str]


def ler_srt(caminho: Path) -> List[Palavra]:
    """Le um .srt e devolve palavras com tempos distribuidos dentro de cada trecho."""
    txt = caminho.read_text(encoding="utf-8-sig", errors="replace")
    palavras: List[Palavra] = []
    padrao = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")
    for bloco in re.split(r"\r?\n\s*\r?\n", txt.strip()):
        linhas = bloco.splitlines()
        for i, l in enumerate(linhas):
            m = padrao.match(l.strip())
            if not m:
                continue
            g = [int(x) for x in m.groups()]
            ini = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 10 ** len(m.group(4))
            fim = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 10 ** len(m.group(8))
            texto = re.sub(r"<[^>]+>|\{[^}]*\}", "", " ".join(linhas[i + 1:])).strip()
            ws = texto.split()
            if not ws or fim <= ini:
                break
            total = sum(len(w) + 1 for w in ws)
            t = ini
            for w in ws:
                dur = (fim - ini) * (len(w) + 1) / total
                palavras.append((t, t + dur, w))
                t += dur
            break
    return palavras


def _quebrar(texto: str, max_linha: int) -> str:
    """Quebra em ate 2 linhas equilibradas (usa \\N do formato ASS)."""
    if len(texto) <= max_linha:
        return texto
    ws = texto.split()
    melhor, pior_caso = texto, 10 ** 9
    for i in range(1, len(ws)):
        a, b = " ".join(ws[:i]), " ".join(ws[i:])
        m = max(len(a), len(b))
        if m < pior_caso:
            pior_caso, melhor = m, a + r"\N" + b
    return melhor


def montar_blocos(palavras: List[Palavra], max_linha: int) -> List[Tuple[float, float, str]]:
    """Agrupa palavras em legendas curtas (ate 2 linhas), cortando em pausas e frases."""
    max_chars = max_linha * 2
    blocos: List[Tuple[float, float, List[Palavra]]] = []
    atual: List[Palavra] = []

    def fecha():
        nonlocal atual
        if atual:
            blocos.append((atual[0][0], atual[-1][1], atual))
            atual = []

    for p in palavras:
        if atual:
            tam = len(" ".join(x[2] for x in atual)) + 1 + len(p[2])
            pausa = p[0] - atual[-1][1]
            if (tam > max_chars or pausa > 0.6 or (p[1] - atual[0][0]) > 3.4
                    or atual[-1][2].endswith((".", "!", "?"))):
                fecha()
        atual.append(p)
    fecha()

    saida = []
    for i, (ini, fim, ws) in enumerate(blocos):
        prox = blocos[i + 1][0] if i + 1 < len(blocos) else fim + 1
        fim2 = min(max(fim + 0.2, ini + 0.5), max(prox - 0.02, ini + 0.3))
        texto = " ".join(w[2] for w in ws)
        texto = texto.replace("{", "(").replace("}", ")")
        saida.append((ini, fim2, _quebrar(texto, max_linha)))
    return saida


def _t_ass(s: float) -> str:
    s = max(0.0, s)
    cs = int(round(s * 100))
    return f"{cs // 360000}:{(cs // 6000) % 60:02d}:{(cs // 100) % 60:02d}.{cs % 100:02d}"


def escolher_fonte(destino: Path) -> str:
    """Copia uma fonte em negrito para a pasta temporaria (o ffmpeg a encontra em fontsdir=.)."""
    cands: List[Tuple[Path, str]] = []
    if os.name == "nt":
        w = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        cands += [(w / "arialbd.ttf", "Arial"), (w / "segoeuib.ttf", "Segoe UI")]
    elif sys.platform == "darwin":
        cands += [(Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"), "Arial"),
                  (Path("/Library/Fonts/Arial Bold.ttf"), "Arial")]
    cands += [(Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"), "DejaVu Sans"),
              (Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"), "Liberation Sans"),
              (Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"), "Liberation Sans")]
    for p, familia in cands:
        if p.is_file():
            try:
                shutil.copy(p, destino / p.name)
                return familia
            except OSError:
                pass
    return "Arial"


def gerar_ass(palavras: List[Palavra], mold: Moldura, destino: Path, familia: str) -> bool:
    tam = round(mold.W * 0.058)                         # ~63 px em 1080 de largura
    max_linha = max(14, int(mold.jw * 0.90 / (0.60 * tam)))
    blocos = montar_blocos(palavras, max_linha)
    if not blocos:
        return False
    margem_lr = mold.jx + 24
    margem_v = mold.H - (mold.jy + mold.jh) + round(mold.H * 0.035)   # logo acima do fim da janela
    contorno = max(3, round(tam * 0.09))
    linhas = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {mold.W}", f"PlayResY: {mold.H}",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,{familia},{tam},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,"
        f"100,100,0,0,1,{contorno},2,2,{margem_lr},{margem_lr},{margem_v},1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for ini, fim, texto in blocos:
        linhas.append(f"Dialogue: 0,{_t_ass(ini)},{_t_ass(fim)},Default,,0,0,0,,{texto}")
    destino.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return True


class Transcritor:
    """Transcreve a fala em portugues (Brasil) com o Whisper (faster-whisper)."""

    def __init__(self, modelo: str, log: Log):
        try:
            from faster_whisper import WhisperModel  # type: ignore
        except ImportError:
            raise ErroFatal(
                "Falta o componente da legenda automatica (faster-whisper). "
                "Rode o Iniciar_Windows.bat de novo ou: pip install faster-whisper")
        self._WhisperModel = WhisperModel
        self.nome = modelo
        self.log = log
        self.dev = "cpu"
        self.modelo = None
        self._carregar()

    @staticmethod
    def _tem_cuda() -> bool:
        try:
            import ctranslate2  # type: ignore
            return ctranslate2.get_cuda_device_count() > 0
        except Exception:
            return False

    def _carregar(self, dev: Optional[str] = None):
        dev = dev or ("cuda" if self._tem_cuda() else "cpu")
        comp = "float16" if dev == "cuda" else "int8"
        self.log(f"Carregando modelo de legenda '{self.nome}' ({'placa de video' if dev == 'cuda' else 'processador'})... "
                 f"na primeira vez ele e baixado da internet (pode demorar).")
        try:
            self.modelo = self._WhisperModel(self.nome, device=dev, compute_type=comp,
                                             cpu_threads=min(os.cpu_count() or 4, 16))
        except Exception:
            if dev == "cuda":
                return self._carregar("cpu")
            raise
        self.dev = dev

    def transcrever(self, caminho: Path) -> List[Palavra]:
        def uma_vez() -> List[Palavra]:
            segs, _ = self.modelo.transcribe(
                str(caminho), language="pt", task="transcribe", beam_size=5,
                word_timestamps=True, vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 400},
                condition_on_previous_text=False,
                initial_prompt="Transcricao em portugues do Brasil, com pontuacao correta.")
            palavras: List[Palavra] = []
            for s in segs:
                for w in (s.words or []):
                    t = w.word.strip()
                    if t:
                        palavras.append((float(w.start), float(w.end), t))
            return palavras

        try:
            return uma_vez()
        except Exception as e:
            if self.dev == "cuda":
                self.log(f"A placa de video falhou na legenda ({e}); continuando pelo processador.")
                self._carregar("cpu")
                return uma_vez()
            raise


# --------------------------------------------------------------------------
# Processamento de um video
# --------------------------------------------------------------------------
def montar_filtro(cfg: Config, caps: dict, info: Info, mold: Moldura, tem_ass: bool) -> str:
    pre = ""
    if info.hdr and caps.get("zscale"):
        pre = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
               "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,")
    elif info.matriz601:
        pre = "scale=in_color_matrix=bt601:out_color_matrix=bt709,"

    if modo_efetivo(cfg.modo, info) == "ajustar":
        f = (f"[0:v]{pre}setsar=1,format=yuv420p,split=2[a][b];"
             f"[a]scale={mold.bw}:{mold.bh}:force_original_aspect_ratio=increase:flags=bicubic,"
             f"crop={mold.bw}:{mold.bh},gblur=sigma=25:steps=2[fundo];"
             f"[b]scale={mold.jw}:{mold.jh}:force_original_aspect_ratio=decrease:flags=lanczos[frente];"
             f"[fundo][frente]overlay=(W-w)/2:(H-h)/2,"
             f"pad={mold.W}:{mold.H}:{mold.bx}:{mold.by}:color=black[base];")
    else:
        f = (f"[0:v]{pre}scale={mold.bw}:{mold.bh}:force_original_aspect_ratio=increase:flags=lanczos,"
             f"crop={mold.bw}:{mold.bh},setsar=1,format=yuv420p,"
             f"pad={mold.W}:{mold.H}:{mold.bx}:{mold.by}:color=black[base];")
    # moldura convertida com a matriz de cores BT.709 (a mesma dos videos de celular)
    f += "[1:v]format=rgba,scale=out_color_matrix=bt709:out_range=tv,format=yuva420p[mold];"
    f += "[base][mold]overlay=0:0:format=yuv420"
    if tem_ass:
        f += "[comp];[comp]ass=legenda.ass:fontsdir=."
    f += ",format=yuv420p[out]"
    return f


def montar_cmd(ff, caps, cfg, mold, entrada, destino, filtro, gpu, audio_copia, cfr) -> List[str]:
    q = QUALIDADES[cfg.qualidade]
    cmd = [ff, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-progress", "pipe:1", "-nostats",
           "-i", str(entrada), "-i", str(mold.png),
           "-filter_complex", filtro, "-map", "[out]", "-map", "0:a?"]
    if gpu:
        cmd += [a.format(cq=q["cq"], cq2=q["cq"] + 2) for a in gpu[1]]
    else:
        cmd += ["-c:v", "libx264", "-preset", q["preset"], "-crf", str(q["crf"]), "-profile:v", "high"]
    cmd += ["-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
            "-color_trc", "bt709", "-color_range", "tv"]
    modo = "cfr" if cfr else "passthrough"
    cmd += ["-fps_mode", modo] if caps.get("fps_mode") else ["-vsync", modo]
    cmd += ["-c:a", "copy"] if audio_copia else ["-c:a", "aac", "-b:a", "256k"]
    cmd += ["-map_metadata", "-1", "-movflags", "+faststart", str(destino)]
    return cmd


def executar_ffmpeg(cmd, cwd, duracao, on_prog, cancel) -> Tuple[int, str]:
    proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", **_kw())
    erros: List[str] = []

    def ler_erros():
        for l in proc.stderr:  # type: ignore[union-attr]
            erros.append(l.rstrip())
            if len(erros) > 200:
                erros.pop(0)

    t = threading.Thread(target=ler_erros, daemon=True)
    t.start()
    try:
        for linha in proc.stdout:  # type: ignore[union-attr]
            if cancel is not None and cancel.is_set():
                proc.terminate()
                break
            k, _, v = linha.strip().partition("=")
            if k in ("out_time_us", "out_time_ms") and duracao > 0 and on_prog:
                try:
                    on_prog(min(1.0, max(0.0, int(v) / 1e6 / duracao)))
                except ValueError:
                    pass
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
    t.join(timeout=3)
    return proc.returncode, "\n".join(erros[-15:])


def processar_video(cfg, ff, caps, mold, gpu, obter_transcritor, entrada: Path, destino: Path,
                    log: Log, on_prog, cancel) -> Tuple[bool, str]:
    info = sondar(ff, entrada)
    if info.largura == 0:
        return False, "nao consegui ler o video (arquivo corrompido ou formato nao suportado)"
    if info.hdr and not caps.get("zscale"):
        log("   aviso: video HDR e este FFmpeg nao converte HDR; as cores podem ficar lavadas.")

    tmp = destino.with_name(destino.stem + ".tmp.mp4")
    destino.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="moldura_") as td:
        tdp = Path(td)
        tem_ass = False
        if cfg.legenda:
            palavras: List[Palavra] = []
            srt = next((entrada.with_suffix(s) for s in (".srt", ".pt.srt", ".pt-BR.srt")
                        if entrada.with_suffix(s).is_file()), None)
            if srt:
                palavras = ler_srt(srt)
                log(f"   legenda: usando o arquivo {srt.name}")
            elif info.tem_audio:
                transcritor = obter_transcritor()
                log("   legenda: transcrevendo a fala em portugues...")
                palavras = transcritor.transcrever(entrada)
            if palavras:
                familia = escolher_fonte(tdp)
                tem_ass = gerar_ass(palavras, mold, tdp / "legenda.ass", familia)
            if not tem_ass:
                log("   legenda: nenhuma fala detectada neste video (segue sem legenda).")

        if cfg.modo == "auto":
            w, h = (info.altura, info.largura) if info.rotacao in (90, 270) else (info.largura, info.altura)
            log(f"   encaixe automatico: {'video inteiro com fundo desfocado' if modo_efetivo('auto', info) == 'ajustar' else 'preenchendo a janela'}"
                f" ({w}x{h})")
        filtro = montar_filtro(cfg, caps, info, mold, tem_ass)
        # audio AAC e copiado sem recodificar (zero perda); outros formatos viram AAC 256k
        copia = info.audio_codec == "aac" or not info.tem_audio
        tentativas = [(copia, False, gpu), (False, True, gpu)]
        if gpu:
            tentativas.append((False, True, None))
        ultimo_erro = ""
        for audio_copia, cfr, g in tentativas:
            if tmp.exists():
                tmp.unlink()
            cmd = montar_cmd(ff, caps, cfg, mold, entrada, tmp, filtro, g, audio_copia, cfr)
            rc, err = executar_ffmpeg(cmd, td, info.duracao, on_prog, cancel)
            if cancel is not None and cancel.is_set():
                break
            if rc == 0 and tmp.exists() and tmp.stat().st_size > 0:
                os.replace(tmp, destino)
                return True, ""
            ultimo_erro = err
    if tmp.exists():
        try:
            tmp.unlink()
        except OSError:
            pass
    if cancel is not None and cancel.is_set():
        return False, "cancelado"
    return False, ultimo_erro or "erro desconhecido do FFmpeg"


# --------------------------------------------------------------------------
# Lote
# --------------------------------------------------------------------------
def _natural(p: Path):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(p))]


def listar_videos(pasta: Path, subpastas: bool, excluir: Path) -> List[Path]:
    achados: List[Path] = []
    fonte = pasta.rglob("*") if subpastas else pasta.iterdir()
    for p in fonte:
        try:
            if not p.is_file() or p.suffix.lower() not in EXTENSOES or p.name.startswith("._"):
                continue
            if excluir in p.parents:
                continue
            achados.append(p)
        except OSError:
            continue
    return sorted(achados, key=_natural)


def _fmt_tempo(s: float) -> str:
    s = int(s)
    h, r = divmod(s, 3600)
    m, s = divmod(r, 60)
    return f"{h}h{m:02d}min" if h else (f"{m}min{s:02d}s" if m else f"{s}s")


def _hms(s: float) -> str:
    s = max(0, int(round(s)))
    return f"{s // 3600:02d}:{(s // 60) % 60:02d}:{s % 60:02d}"


def rodar_lote(cfg: Config, log: Log = print, on_geral=None, on_video=None, cancel=None,
               on_tempo=None, decidir=None) -> Resumo:
    """Processa o lote.

    on_tempo(decorrido_s, restante_s_ou_None, fracao_0_a_1): tempos do lote (a previsao pesa os
        videos pelo tamanho do arquivo).
    decidir(lista_de_nomes) -> (acao, escolhidos): chamado quando ja existem videos editados;
        acao = "pular" | "refazer" | "selecionados" | "cancelar".
    """
    t0 = time.time()
    R = Resumo()
    entrada = Path(cfg.entrada.strip().strip('"')).expanduser().resolve()
    if not entrada.is_dir():
        raise ValueError(f"A pasta dos videos nao existe: {entrada}")
    saida = (Path(cfg.saida.strip().strip('"')).expanduser().resolve() if cfg.saida.strip()
             else entrada / NOME_PASTA_SAIDA)
    saida.mkdir(parents=True, exist_ok=True)
    R.saida = str(saida)
    cfg.limite = max(1, min(LIMITE_MAXIMO, int(cfg.limite)))

    arq_log = None
    try:
        arq_log = open(saida / "processamento.log", "a", encoding="utf-8")
    except OSError:
        pass

    def log2(msg: str):
        log(msg)
        if arq_log:
            arq_log.write(time.strftime("%H:%M:%S ") + msg + "\n")
            arq_log.flush()

    try:
        log2(f"=== Moldura em Lote {VERSAO} - {time.strftime('%d/%m/%Y %H:%M')} ===")
        ff, caps = escolher_ffmpeg(cfg.legenda)
        log2(f"FFmpeg {caps['versao']} ({ff})")
        gpu = detectar_gpu(ff, caps, log2) if cfg.gpu else None

        with tempfile.TemporaryDirectory(prefix="moldura_png_") as pasta_png:
            mold = preparar_moldura(Path(cfg.moldura.strip().strip('"')).expanduser().resolve(),
                                    cfg.largura, Path(pasta_png), log2)

            # limpa restos de execucoes interrompidas
            for velho in saida.rglob("*.tmp.mp4"):
                try:
                    velho.unlink()
                except OSError:
                    pass

            videos = listar_videos(entrada, cfg.subpastas, saida)
            usados = set()
            itens = []  # (video, destino, nome na lista, ja_editado)
            for v in videos:
                rel = v.relative_to(entrada) if cfg.subpastas else Path(v.name)
                dest = saida / rel.with_suffix(".mp4")
                if dest in usados:
                    dest = dest.with_name(f"{dest.stem} ({v.suffix.lower().lstrip('.')}).mp4")
                usados.add(dest)
                try:
                    ja = dest.is_file() and dest.stat().st_size > 0
                except OSError:
                    ja = False
                itens.append((v, dest, rel.as_posix(), ja))
            existentes = [nome for _, _, nome, ja in itens if ja]

            acao, escolhidos = "refazer", set()
            if existentes:
                politica = "refazer" if cfg.sobrescrever else cfg.existentes
                log2(f"{len(existentes)} video(s) desta pasta ja foram editados antes (ja existem em '{saida.name}').")
                if politica == "perguntar" and decidir is not None:
                    acao, esc = decidir(list(existentes))
                    escolhidos = set(esc or [])
                elif politica == "refazer":
                    acao = "refazer"
                else:
                    acao = "pular"
                    if politica == "perguntar":
                        log2("   (nao ha como perguntar agora: os ja editados serao pulados; "
                             "use --existentes refazer para refazer)")
                if acao == "cancelar":
                    R.cancelado = True
                    log2("Cancelado por voce antes de comecar: nada foi alterado.")
                    return R
                if acao == "pular":
                    log2("   -> pulando os ja editados; so os novos serao feitos.")
                elif acao == "refazer":
                    log2("   -> refazendo os ja editados (o arquivo antigo so e trocado quando o novo ficar pronto).")
                else:
                    log2(f"   -> refazendo {len(escolhidos)} dos {len(existentes)} ja editados; os outros serao pulados.")

            pend: List[Tuple[Path, Path]] = []
            for v, dest, nome, ja in itens:
                if (not ja) or acao == "refazer" or (acao == "selecionados" and nome in escolhidos):
                    pend.append((v, dest))
                else:
                    R.puladas += 1
            lote = pend[:cfg.limite]
            R.restantes = len(pend) - len(lote)
            log2(f"Videos encontrados: {len(videos)} | ja editados e pulados: {R.puladas} | "
                 f"nesta execucao: {len(lote)} | sobram para a proxima: {R.restantes}")
            if not lote:
                log2("Nada para fazer.")
                return R

            try:
                livre = shutil.disk_usage(saida).free
                precisa = sum(v.stat().st_size for v, _ in lote) * 1.3
                if livre < precisa:
                    log2(f"AVISO: pouco espaco livre no disco ({livre / 1e9:.1f} GB livres; "
                         f"estimativa de uso {precisa / 1e9:.1f} GB).")
            except OSError:
                pass

            estado = {}

            def obter_transcritor():  # so carrega o modelo quando algum video precisar
                if "t" not in estado:
                    estado["t"] = Transcritor(cfg.modelo, log2)
                return estado["t"]

            pesos = []
            for v, _ in lote:
                try:
                    pesos.append(max(1, v.stat().st_size))
                except OSError:
                    pesos.append(1)
            total_peso = float(sum(pesos))
            feito = 0.0
            t_lote = time.time()

            def tempos(frac_video: float, idx: int):
                f = (feito + pesos[idx] * frac_video) / total_peso
                dec = time.time() - t_lote
                rest = dec * (1 - f) / f if (f > 0.003 and dec >= 6) else None
                return dec, rest, f

            def fazer_prog(idx: int):
                def prog(frac: float):
                    if on_video:
                        on_video(frac)
                    if on_tempo:
                        on_tempo(*tempos(frac, idx))
                return prog

            if on_tempo:
                on_tempo(0.0, None, 0.0)

            for i, (v, dest) in enumerate(lote, 1):
                if cancel is not None and cancel.is_set():
                    R.cancelado = True
                    break
                if on_geral:
                    on_geral(i - 1, len(lote), v.name)
                if on_video:
                    on_video(0.0)
                ti = time.time()
                log2(f"[{i}/{len(lote)}] {v.name}")
                try:
                    ok, erro = processar_video(cfg, ff, caps, mold, gpu, obter_transcritor, v, dest,
                                               log2, fazer_prog(i - 1), cancel)
                except ErroFatal:
                    raise
                except Exception as e:  # um video com problema nao derruba o lote
                    ok, erro = False, f"{type(e).__name__}: {e}"
                if ok:
                    R.ok += 1
                    feito += pesos[i - 1]
                    dec, rest, f = tempos(0.0, i - 1)
                    extra = f" | restante ~{_hms(rest)}" if (rest is not None and i < len(lote)) else ""
                    log2(f"   pronto em {_fmt_tempo(time.time() - ti)} | decorrido {_hms(dec)}{extra} | {f * 100:.0f}% do lote")
                    if on_tempo:
                        on_tempo(dec, rest, f)
                elif erro == "cancelado":
                    R.cancelado = True
                    log2("   cancelado.")
                    break
                else:
                    feito += pesos[i - 1]
                    R.falhas.append((v.name, erro))
                    log2(f"   FALHOU: {erro.splitlines()[-1] if erro else 'erro'}")
                    if arq_log and erro:
                        arq_log.write(erro + "\n")
                    if on_tempo:
                        on_tempo(*tempos(0.0, i - 1))
            if on_geral:
                on_geral(R.ok + len(R.falhas), len(lote), "")
            if on_tempo and not R.cancelado:
                on_tempo(time.time() - t_lote, 0.0, 1.0)

        R.segundos = time.time() - t_lote
        log2("-" * 50)
        log2(f"Concluidos: {R.ok} | Falhas: {len(R.falhas)} | Tempo: {_fmt_tempo(R.segundos)}"
             + (" | CANCELADO" if R.cancelado else ""))
        for nome, e in R.falhas:
            log2(f"  falhou: {nome} -> {e.splitlines()[-1] if e else ''}")
        if R.restantes and not R.cancelado:
            log2(f"Ainda faltam {R.restantes} videos: rode de novo para fazer o proximo lote.")
        log2(f"Videos prontos em: {saida}")
        return R
    finally:
        if arq_log:
            arq_log.close()


# --------------------------------------------------------------------------
# Interface grafica
# --------------------------------------------------------------------------
def abrir_gui(cfg0: Config):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    from tkinter.scrolledtext import ScrolledText

    try:  # nitidez em telas com escala no Windows
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # type: ignore[attr-defined]
    except Exception:
        pass

    root = tk.Tk()
    root.title("Moldura em Lote")
    root.geometry("900x840")
    root.minsize(780, 700)

    MODOS = {"Automático (em pé preenche a janela; deitado aparece inteiro)": "auto",
             "Sempre preencher a janela (corta um pouco as bordas)": "preencher",
             "Sempre mostrar o vídeo inteiro (fundo desfocado nas sobras)": "ajustar"}
    QUALS = {"Alta - recomendada (praticamente sem perda)": "alta",
             "Máxima (arquivo maior e mais lento)": "maxima",
             "Rápida (qualidade boa, bem mais rápido)": "rapida"}
    RESOS = {"1080 x 1920  (padrão do Shorts)": 1080,
             "1440 x 2560": 1440,
             "2160 x 3840  (4K)": 2160}
    MODELOS = {"small - equilibrado (recomendado)": "small",
               "base - mais rápido, menos preciso": "base",
               "medium - mais preciso, mais lento": "medium"}

    v_entrada = tk.StringVar(value=cfg0.entrada)
    v_saida = tk.StringVar(value=cfg0.saida)
    v_moldura = tk.StringVar(value=cfg0.moldura)
    v_limite = tk.IntVar(value=cfg0.limite)
    v_modo = tk.StringVar(value=list(MODOS)[0])
    v_qual = tk.StringVar(value=list(QUALS)[0])
    v_reso = tk.StringVar(value=list(RESOS)[0])
    v_modelo = tk.StringVar(value=list(MODELOS)[0])
    v_legenda = tk.BooleanVar(value=cfg0.legenda)
    v_gpu = tk.BooleanVar(value=cfg0.gpu)
    v_sub = tk.BooleanVar(value=False)

    fila: "queue.Queue" = queue.Queue()
    cancel = threading.Event()
    estado_t = {"ativo": False, "dec": 0.0, "rest": None, "frac": 0.0, "t_msg": 0.0}

    main = ttk.Frame(root, padding=12)
    main.pack(fill="both", expand=True)
    main.columnconfigure(1, weight=1)

    def linha_pasta(r, rotulo, var, comando):
        ttk.Label(main, text=rotulo).grid(row=r, column=0, sticky="w", pady=3)
        ttk.Entry(main, textvariable=var).grid(row=r, column=1, sticky="ew", padx=6, pady=3)
        ttk.Button(main, text="Escolher...", command=comando).grid(row=r, column=2, pady=3)

    def esc_entrada():
        p = filedialog.askdirectory(title="Pasta com os vídeos", initialdir=v_entrada.get() or None)
        if p:
            v_entrada.set(os.path.normpath(p))
            v_saida.set(os.path.join(os.path.normpath(p), NOME_PASTA_SAIDA))

    def esc_saida():
        p = filedialog.askdirectory(title="Pasta onde salvar os vídeos prontos")
        if p:
            v_saida.set(os.path.normpath(p))

    def esc_moldura():
        p = filedialog.askopenfilename(title="Moldura (PNG)", filetypes=[("Imagem", "*.png *.webp *.jpg *.jpeg")])
        if p:
            v_moldura.set(os.path.normpath(p))

    linha_pasta(0, "Pasta dos vídeos:", v_entrada, esc_entrada)
    linha_pasta(1, "Salvar em:", v_saida, esc_saida)
    linha_pasta(2, "Moldura (PNG):", v_moldura, esc_moldura)

    def combo(r, rotulo, var, valores):
        ttk.Label(main, text=rotulo).grid(row=r, column=0, sticky="w", pady=3)
        ttk.Combobox(main, textvariable=var, values=list(valores), state="readonly").grid(
            row=r, column=1, columnspan=2, sticky="ew", padx=6, pady=3)

    combo(3, "Encaixe do vídeo:", v_modo, MODOS)
    combo(4, "Qualidade:", v_qual, QUALS)
    combo(5, "Resolução final:", v_reso, RESOS)

    ttk.Label(main, text="Vídeos por execução (máx. 500):").grid(row=6, column=0, sticky="w", pady=3)
    ttk.Spinbox(main, from_=1, to=LIMITE_MAXIMO, textvariable=v_limite, width=8).grid(
        row=6, column=1, sticky="w", padx=6, pady=3)

    ttk.Separator(main).grid(row=7, column=0, columnspan=3, sticky="ew", pady=8)
    ttk.Checkbutton(main, text="Adicionar legenda em português (BR) - transcrição automática da fala",
                    variable=v_legenda).grid(row=8, column=0, columnspan=3, sticky="w")
    combo(9, "Modelo da legenda:", v_modelo, MODELOS)
    ttk.Checkbutton(main, text="Usar a placa de vídeo para acelerar, se houver (a CPU dá qualidade um pouco melhor)",
                    variable=v_gpu).grid(row=10, column=0, columnspan=3, sticky="w", pady=(6, 0))
    ttk.Checkbutton(main, text="Incluir vídeos das subpastas", variable=v_sub).grid(
        row=11, column=0, columnspan=3, sticky="w")
    ttk.Label(main, foreground="#555555",
              text="Se houver vídeos já editados na pasta de saída, o programa avisa e pergunta: "
                   "pular, refazer ou cancelar.").grid(row=12, column=0, columnspan=3, sticky="w", pady=(4, 0))

    botoes = ttk.Frame(main)
    botoes.grid(row=13, column=0, columnspan=3, sticky="ew", pady=10)
    btn_ini = ttk.Button(botoes, text="▶  Iniciar")
    btn_ini.pack(side="left")
    btn_par = ttk.Button(botoes, text="■  Parar", state="disabled")
    btn_par.pack(side="left", padx=8)
    btn_abrir = ttk.Button(botoes, text="Abrir pasta de saída")
    btn_abrir.pack(side="right")

    lbl_geral = ttk.Label(main, text="Pronto para começar.")
    lbl_geral.grid(row=14, column=0, columnspan=3, sticky="w")
    lbl_tempo = ttk.Label(main, text="", font=("Segoe UI", 10, "bold"))
    lbl_tempo.grid(row=15, column=0, columnspan=3, sticky="w", pady=(2, 4))
    pb_geral = ttk.Progressbar(main, maximum=100)
    pb_geral.grid(row=16, column=0, columnspan=3, sticky="ew", pady=2)
    pb_video = ttk.Progressbar(main, maximum=100)
    pb_video.grid(row=17, column=0, columnspan=3, sticky="ew", pady=2)

    caixa = ScrolledText(main, height=14, state="disabled", font=("Consolas", 9))
    caixa.grid(row=18, column=0, columnspan=3, sticky="nsew", pady=(8, 0))
    main.rowconfigure(18, weight=1)
    ttk.Label(main, text="Créditos: @116matheus", foreground="#555555").grid(
        row=19, column=0, columnspan=3, sticky="e", pady=(8, 0))

    def escreve(msg: str):
        caixa.configure(state="normal")
        caixa.insert("end", msg + "\n")
        caixa.see("end")
        caixa.configure(state="disabled")

    def abrir_saida():
        pasta = v_saida.get().strip() or os.path.join(v_entrada.get(), NOME_PASTA_SAIDA)
        if not os.path.isdir(pasta):
            messagebox.showinfo("Moldura em Lote", "A pasta de saída ainda não existe.")
            return
        try:
            if os.name == "nt":
                os.startfile(pasta)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", pasta])
            else:
                subprocess.Popen(["xdg-open", pasta])
        except Exception as e:
            messagebox.showerror("Moldura em Lote", str(e))

    def perguntar_existentes(nomes):
        """Janela: o que fazer com os videos ja editados. Roda na thread da janela."""
        res = {"acao": "cancelar", "sel": []}
        dlg = tk.Toplevel(root)
        dlg.title("Vídeos já editados")
        dlg.geometry("640x480")
        dlg.transient(root)
        dlg.grab_set()
        ttk.Label(dlg, justify="left", padding=10,
                  text=f"{len(nomes)} vídeo(s) desta pasta já foram editados antes\n"
                       "(eles já existem na pasta de saída).\nO que você quer fazer com eles?").pack(anchor="w")
        quadro = ttk.Frame(dlg, padding=(10, 0))
        quadro.pack(fill="both", expand=True)
        barra = ttk.Scrollbar(quadro)
        barra.pack(side="right", fill="y")
        lista = tk.Listbox(quadro, selectmode="extended", yscrollcommand=barra.set)
        lista.pack(side="left", fill="both", expand=True)
        barra.configure(command=lista.yview)
        for n in nomes:
            lista.insert("end", n)
        ttk.Label(dlg, padding=(10, 6), wraplength=600, justify="left",
                  text="Para refazer só alguns, selecione-os na lista (Ctrl ou Shift) e clique em "
                       "\"Refazer selecionados\".").pack(anchor="w")

        def escolher(acao):
            sel = [nomes[i] for i in lista.curselection()]
            if acao == "selecionados" and not sel:
                messagebox.showinfo("Moldura em Lote", "Selecione na lista pelo menos um vídeo para refazer.")
                return
            res["acao"], res["sel"] = acao, sel
            dlg.destroy()

        bot = ttk.Frame(dlg, padding=10)
        bot.pack(fill="x")
        ttk.Button(bot, text="Pular os já editados", command=lambda: escolher("pular")).pack(side="left")
        ttk.Button(bot, text="Refazer todos", command=lambda: escolher("refazer")).pack(side="left", padx=6)
        ttk.Button(bot, text="Refazer selecionados", command=lambda: escolher("selecionados")).pack(side="left")
        ttk.Button(bot, text="Cancelar", command=lambda: escolher("cancelar")).pack(side="right")
        dlg.protocol("WM_DELETE_WINDOW", lambda: escolher("cancelar"))
        root.wait_window(dlg)
        return res["acao"], res["sel"]

    def decidir_gui(nomes):
        """Chamada pela thread de trabalho: espera a resposta do usuario na janela."""
        resp: "queue.Queue" = queue.Queue(maxsize=1)
        fila.put(("decidir", nomes, resp))
        return resp.get()

    def atualiza_tempo():
        e = estado_t
        if not e["ativo"]:
            return
        agora = time.time()
        passou = agora - e["t_msg"]
        dec = e["dec"] + passou
        if e["rest"] is None:
            restante = "calculando..."
            previsao = ""
        else:
            rest = max(0.0, e["rest"] - passou)
            restante = "~" + _hms(rest)
            previsao = "   |   Termina por volta de " + time.strftime("%H:%M", time.localtime(agora + rest))
        lbl_tempo.configure(text=f"Decorrido: {_hms(dec)}   |   Restante: {restante}{previsao}"
                                 f"   |   {e['frac'] * 100:.0f}% do lote")

    def iniciar():
        try:
            limite = int(v_limite.get())
        except Exception:
            limite = LIMITE_MAXIMO
        cfg = Config(entrada=v_entrada.get().strip(), saida=v_saida.get().strip(),
                     moldura=v_moldura.get().strip(), limite=max(1, min(LIMITE_MAXIMO, limite)),
                     largura=RESOS.get(v_reso.get(), 1080), modo=MODOS.get(v_modo.get(), "auto"),
                     qualidade=QUALS.get(v_qual.get(), "alta"), legenda=bool(v_legenda.get()),
                     modelo=MODELOS.get(v_modelo.get(), "small"), gpu=bool(v_gpu.get()),
                     subpastas=bool(v_sub.get()), existentes="perguntar")
        cancel.clear()
        btn_ini.configure(state="disabled")
        btn_par.configure(state="normal")
        pb_geral["value"] = 0
        pb_video["value"] = 0
        estado_t.update(ativo=False, dec=0.0, rest=None, frac=0.0, t_msg=0.0)
        lbl_tempo.configure(text="Preparando...")

        def trabalho():
            try:
                r = rodar_lote(cfg, log=lambda m: fila.put(("log", m)),
                               on_geral=lambda a, b, n: fila.put(("geral", a, b, n)),
                               on_video=lambda f: fila.put(("video", f)), cancel=cancel,
                               on_tempo=lambda d, r, f: fila.put(("tempo", d, r, f)),
                               decidir=decidir_gui)
                fila.put(("fim", r))
            except Exception as e:
                fila.put(("erro", str(e)))

        threading.Thread(target=trabalho, daemon=True).start()

    def parar():
        cancel.set()
        btn_par.configure(state="disabled")
        escreve("Parando... o vídeo em andamento será descartado; os que já ficaram prontos continuam salvos.")

    def fim_execucao():
        btn_ini.configure(state="normal")
        btn_par.configure(state="disabled")

    def ciclo():
        try:
            while True:
                item = fila.get_nowait()
                tipo = item[0]
                if tipo == "log":
                    escreve(item[1])
                elif tipo == "geral":
                    _, feitos, total, nome = item
                    pb_geral["value"] = 100.0 * feitos / max(1, total)
                    lbl_geral.configure(text=f"Vídeo {min(feitos + 1, total)} de {total}: {nome}" if nome
                                        else f"{feitos} de {total} vídeos processados")
                elif tipo == "video":
                    pb_video["value"] = 100.0 * item[1]
                elif tipo == "tempo":
                    estado_t.update(ativo=True, dec=item[1], rest=item[2], frac=item[3], t_msg=time.time())
                elif tipo == "decidir":
                    try:
                        acao, sel = perguntar_existentes(item[1])
                    except Exception:
                        acao, sel = "cancelar", []
                    item[2].put((acao, sel))
                elif tipo == "fim":
                    r: Resumo = item[1]
                    estado_t["ativo"] = False
                    lbl_tempo.configure(text=(f"Tempo total: {_hms(r.segundos)}" if r.segundos else ""))
                    fim_execucao()
                    pb_video["value"] = 0
                    msg = f"Concluídos: {r.ok}\nFalhas: {len(r.falhas)}\nPulados (já editados): {r.puladas}"
                    if r.restantes:
                        msg += f"\nAinda faltam {r.restantes} vídeos - clique em Iniciar de novo para o próximo lote."
                    if r.cancelado:
                        msg = "Cancelado.\n" + msg
                    messagebox.showinfo("Moldura em Lote", msg)
                elif tipo == "erro":
                    estado_t["ativo"] = False
                    fim_execucao()
                    escreve("ERRO: " + item[1])
                    messagebox.showerror("Moldura em Lote", item[1])
        except queue.Empty:
            pass
        except Exception as e:  # nunca deixa a janela parar de atualizar
            try:
                escreve(f"(erro interno na janela: {e})")
            except Exception:
                pass
        try:
            atualiza_tempo()
        finally:
            root.after(150, ciclo)

    def fechar():
        if btn_ini["state"] == "disabled":
            if not messagebox.askyesno("Moldura em Lote", "Ainda está processando. Parar e sair?"):
                return
            cancel.set()
        root.destroy()

    btn_ini.configure(command=iniciar)
    btn_par.configure(command=parar)
    btn_abrir.configure(command=abrir_saida)
    root.protocol("WM_DELETE_WINDOW", fechar)
    escreve(f"Moldura em Lote {VERSAO}. Escolha as pastas e clique em Iniciar.")
    root.after(150, ciclo)
    root.mainloop()


# --------------------------------------------------------------------------
# Linha de comando
# --------------------------------------------------------------------------
def _perguntar(texto: str, padrao: str) -> str:
    r = input(f"{texto} [{padrao}]: ").strip()
    return r or padrao


def decidir_texto(nomes: List[str]):
    """Pergunta no terminal o que fazer com os videos ja editados."""
    print(f"\n{len(nomes)} video(s) ja foram editados antes:")
    for n in nomes[:15]:
        print("  -", n)
    if len(nomes) > 15:
        print(f"  ... e mais {len(nomes) - 15}")
    while True:
        r = input("O que fazer? [P]ular os ja editados / [R]efazer todos / [C]ancelar: ").strip().lower()
        if r[:1] == "p":
            return "pular", []
        if r[:1] == "r":
            return "refazer", []
        if r[:1] == "c":
            return "cancelar", []


def modo_texto(cfg: Config):
    print("Moldura em Lote - modo texto (a janela grafica nao esta disponivel neste computador)")
    cfg.entrada = _perguntar("Pasta dos videos", cfg.entrada).strip('"')
    cfg.limite = int(_perguntar("Quantos videos nesta execucao (max 500)", str(cfg.limite)))
    cfg.legenda = _perguntar("Adicionar legenda em portugues? (s/n)", "n").lower().startswith("s")
    return cfg


def main(argv: Optional[List[str]] = None) -> int:
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass

    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(
        prog="moldura_videos.py", add_help=False,
        description="Coloca videos dentro de uma moldura (Shorts 9:16), em lote, sem perder qualidade.")
    p.add_argument("-h", "--ajuda", "--help", action="help", help="mostra esta ajuda")
    p.add_argument("-e", "--entrada", help=f"pasta dos videos (padrao: {PASTA_PADRAO})")
    p.add_argument("-s", "--saida", help=f"pasta de saida (padrao: <entrada>\\{NOME_PASTA_SAIDA})")
    p.add_argument("-m", "--moldura", help="imagem PNG da moldura (padrao: moldura.png ao lado do programa)")
    p.add_argument("-n", "--limite", type=int, default=LIMITE_MAXIMO, help="maximo de videos por execucao (ate 500)")
    p.add_argument("--modo", choices=["auto", "preencher", "ajustar"], default="auto",
                   help="auto = videos em pe preenchem a janela e videos deitados aparecem inteiros; "
                        "preencher = sempre ocupa toda a janela (corta as bordas); "
                        "ajustar = sempre mostra o video inteiro com fundo desfocado")
    p.add_argument("--qualidade", choices=list(QUALIDADES), default="alta")
    p.add_argument("--resolucao", type=int, choices=[1080, 1440, 2160], default=1080,
                   help="largura final: 1080 (1080x1920), 1440 ou 2160 (4K)")
    p.add_argument("-l", "--legenda", action="store_true", help="adiciona legenda automatica em portugues (BR)")
    p.add_argument("--modelo", default="small", choices=["tiny", "base", "small", "medium", "large-v3"],
                   help="modelo do Whisper para a legenda (small = equilibrado)")
    p.add_argument("--gpu", action="store_true", help="tenta usar a placa de video para codificar")
    p.add_argument("--subpastas", action="store_true", help="inclui videos das subpastas")
    p.add_argument("--existentes", choices=["perguntar", "pular", "refazer"], default="perguntar",
                   help="o que fazer com videos ja editados (que ja existem na saida): perguntar (padrao), "
                        "pular ou refazer")
    p.add_argument("--sobrescrever", action="store_true", help="o mesmo que --existentes refazer")
    p.add_argument("--sem-janela", action="store_true", help="nao abrir a janela grafica")
    args = p.parse_args(argv)

    cfg = Config(entrada=args.entrada or PASTA_PADRAO, saida=args.saida or "",
                 moldura=args.moldura or str(AQUI / "moldura.png"),
                 limite=max(1, min(LIMITE_MAXIMO, args.limite)), largura=args.resolucao,
                 modo=args.modo, qualidade=args.qualidade, legenda=args.legenda, modelo=args.modelo,
                 gpu=args.gpu, subpastas=args.subpastas, sobrescrever=args.sobrescrever,
                 existentes=args.existentes)

    if not argv:  # sem argumentos: janela
        if not Path(cfg.entrada).is_dir():
            cfg.entrada = str(Path.home())
        cfg.saida = str(Path(cfg.entrada) / NOME_PASTA_SAIDA)
        try:
            import tkinter  # noqa: F401
        except ImportError:
            cfg = modo_texto(cfg)
        else:
            abrir_gui(cfg)
            return 0

    cancel = threading.Event()
    try:
        interativo = sys.stdin is not None and sys.stdin.isatty()
        r = rodar_lote(cfg, log=print, cancel=cancel, decidir=decidir_texto if interativo else None)
    except KeyboardInterrupt:
        cancel.set()
        print("\nInterrompido. O que ja ficou pronto foi mantido; rode de novo para continuar.")
        return 130
    except (ValueError, RuntimeError, FileNotFoundError) as e:  # ErroFatal herda de RuntimeError
        print(f"ERRO: {e}")
        return 2
    return 0 if not r.falhas else 1


if __name__ == "__main__":
    sys.exit(main())
