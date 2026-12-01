#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MOLDURA EM LOTE
===============
Coloca videos dentro da area transparente/branca de uma moldura (formato
YouTube Shorts 9:16), em lote (ate 500 por execucao), sem perder qualidade,
com legenda automatica opcional no idioma falado.

Funciona em Windows, macOS e Linux (Python 3.9+ e FFmpeg).

  Sem argumentos  -> abre a janela do programa.
  Com argumentos  -> roda direto no terminal (veja --ajuda).

Exemplo:
  python moldura_videos.py --entrada "C:\\Meus Videos" --legenda --limite 500
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import webbrowser
from contextlib import closing
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import idiomas_moldurama as idiomas
import atualizar_moldurama as atualizador
from idiomas_moldurama import tr

VERSAO = "1.1"
INSTAGRAM_AUTOR = "116matheus"
URL_INSTAGRAM = f"https://www.instagram.com/{INSTAGRAM_AUTOR}/"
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
    limite: Optional[int] = LIMITE_MAXIMO
    largura: int = 1080            # 1080 -> 1080x1920 | 1440 -> 1440x2560 | 2160 -> 2160x3840
    modo: str = "auto"             # auto | preencher (corta) | ajustar (video inteiro, fundo desfocado)
    qualidade: str = "alta"        # maxima | alta | rapida
    legenda: bool = False
    modelo: str = "small"          # modelo do Whisper: tiny/base/small/medium/large-v3
    idioma_legenda: str = "auto"
    gpu: bool = False
    subpastas: bool = False
    sobrescrever: bool = False     # o mesmo que existentes="refazer"
    existentes: str = "perguntar"  # videos ja editados: perguntar | pular | refazer
    exportar_srt: bool = False
    fonte_legenda: str = "Automática"
    cor_legenda: str = "#FFFFFF"
    posicao_legenda: str = "inferior"
    ajustes: dict = field(default_factory=dict)
    legendas_editadas: dict = field(default_factory=dict)
    estilos_editados: dict = field(default_factory=dict)
    somente_videos: Optional[Tuple[str, ...]] = None
    arquivo_entrada: Optional[str] = None


@dataclass
class Resumo:
    ok: int = 0
    falhas: List[Tuple[str, str]] = field(default_factory=list)
    puladas: int = 0
    restantes: int = 0
    cancelado: bool = False
    segundos: float = 0.0
    saida: str = ""


def registrar_lote_para_instagram(pasta_config: Path, resumo: Resumo) -> bool:
    """Retorna True em todo terceiro lote elegível deste usuário do sistema."""
    if resumo.cancelado or resumo.ok < 1:
        return False
    pasta_config.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(pasta_config / "execucoes.sqlite3")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS instagram (id INTEGER PRIMARY KEY, lotes INTEGER NOT NULL)")
        db.execute("INSERT OR IGNORE INTO instagram (id, lotes) VALUES (1, 0)")
        db.execute("UPDATE instagram SET lotes = (lotes + 1) % 3 WHERE id = 1")
        lotes, = db.execute("SELECT lotes FROM instagram WHERE id = 1").fetchone()
        return lotes == 0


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
            tr("FFmpeg nao encontrado. Use o arquivo Iniciar_Windows.bat (ele instala tudo) ou instale o FFmpeg e coloque no PATH."))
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
            tr("Esse FFmpeg nao tem suporte a legendas (filtro 'ass'). Instale uma versao completa (no Windows: winget install Gyan.FFmpeg) ou rode sem legenda."))
    raise RuntimeError(tr("O FFmpeg encontrado nao tem o codificador H.264 (libx264). Instale uma versao completa do FFmpeg."))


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
            log(tr("Placa de video detectada: usando {p1}.", p1=nome))
            return nome, args
    log(tr("Nenhuma placa de video compativel encontrada: usando o processador (melhor qualidade)."))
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
        raise FileNotFoundError(tr("Moldura nao encontrada: {p1}", p1=caminho))
    W = largura - largura % 2
    H = round(W * 16 / 9)
    H -= H % 2
    im = Image.open(caminho).convert("RGBA")
    if abs(im.width / im.height - 9 / 16) > 0.02:
        log(tr("AVISO: a moldura nao e 9:16 ({p1}x{p2}); sera esticada para {p3}x{p4}.", p1=im.width, p2=im.height, p3=W, p4=H))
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
            raise ValueError(tr("Nao encontrei a janela do meio da moldura (area transparente ou branca)."))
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
        log(tr("Moldura sem transparencia: a janela branca foi detectada e recortada automaticamente."))

    jw, jh = x1 - x0 + 1, y1 - y0 + 1
    if jw < W * 0.3 or jh < H * 0.3:
        raise ValueError(tr("A janela encontrada na moldura e pequena demais; confira o arquivo da moldura."))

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
    log(tr("Moldura pronta: {p1}x{p2}, janela do video {p3}x{p4} (posicao {p5},{p6}).", p1=W, p2=H, p3=jw, p4=jh, p5=x0, p6=y0))
    return Moldura(png, W, H, x0, y0, jw, jh, bx, by, bw, bh)


# --------------------------------------------------------------------------
# Legendas
# --------------------------------------------------------------------------
Palavra = Tuple[float, float, str]
LETRAS_CJK = r"[\u3040-\u30ff\u3400-\u9fff]"


def unir_palavras(palavras):
    texto = " ".join(palavras)
    return re.sub(rf"(?<={LETRAS_CJK}) (?={LETRAS_CJK}|[、。！？])|(?<=[、。！？]) (?={LETRAS_CJK})",
                  "", texto)


def largura_texto(texto):
    return sum(2 if unicodedata.east_asian_width(c) in ("F", "W") else 1 for c in texto)


def ler_blocos_srt(txt: str) -> List[Palavra]:
    trechos = []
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
            if texto and fim > ini:
                trechos.append((ini, fim, texto))
            break
    return trechos


def escrever_srt(blocos: List[Palavra]) -> str:
    def tempo(segundos):
        ms = max(0, round(segundos * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"

    linhas = []
    for i, (ini, fim, texto) in enumerate(blocos, 1):
        linhas.extend((str(i), f"{tempo(ini)} --> {tempo(fim)}", texto.replace(r"\N", "\n"), ""))
    return "\n".join(linhas)


def _quebrar(texto: str, max_linha: int) -> str:
    """Quebra em ate 2 linhas equilibradas (usa \\N do formato ASS)."""
    if largura_texto(texto) <= max_linha:
        return texto
    pontos = [i for i, c in enumerate(texto) if c.isspace()]
    if re.search(LETRAS_CJK, texto):
        pontos.extend(m.start() for m in re.finditer(rf"(?<={LETRAS_CJK})(?={LETRAS_CJK})", texto))
    i = min(pontos, key=lambda i: abs(largura_texto(texto[:i]) - largura_texto(texto[i:])), default=0)
    return texto[:i].rstrip() + r"\N" + texto[i:].lstrip() if i else texto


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
            tam = largura_texto(unir_palavras([*(x[2] for x in atual), p[2]]))
            pausa = p[0] - atual[-1][1]
            if (tam > max_chars or pausa > 0.6 or (p[1] - atual[0][0]) > 3.4
                    or atual[-1][2].endswith((".", "!", "?", "。", "！", "？", "؟"))):
                fecha()
        atual.append(p)
    fecha()

    saida = []
    for i, (ini, fim, ws) in enumerate(blocos):
        prox = blocos[i + 1][0] if i + 1 < len(blocos) else fim + 1
        fim2 = min(max(fim + 0.2, ini + 0.5), max(prox - 0.02, ini + 0.3))
        texto = unir_palavras(w[2] for w in ws)
        texto = texto.replace("{", "(").replace("}", ")")
        saida.append((ini, fim2, _quebrar(texto, max_linha)))
    return saida


def _t_ass(s: float) -> str:
    s = max(0.0, s)
    cs = int(round(s * 100))
    return f"{cs // 360000}:{(cs // 6000) % 60:02d}:{(cs // 100) % 60:02d}.{cs % 100:02d}"


def escolher_fonte(destino: Path, blocos: List[Palavra]) -> str:
    """Copia uma fonte em negrito para a pasta temporaria (o ffmpeg a encontra em fontsdir=.)."""
    cands: List[Tuple[Path, str]] = []
    if os.name == "nt":
        w = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        texto = " ".join(b[2] for b in blocos)
        if re.search(r"[\u3040-\u30ff]", texto):
            cands.append((w / "msgothic.ttc", "MS Gothic"))
        elif re.search(r"[\uac00-\ud7af]", texto):
            cands.append((w / "malgunbd.ttf", "Malgun Gothic"))
        elif re.search(r"[\u3400-\u9fff]", texto):
            cands.append((w / "msyh.ttc", "Microsoft YaHei"))
        elif re.search(r"[\u0900-\u0d7f]", texto):
            cands.append((w / "Nirmala.ttc", "Nirmala UI"))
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


def blocos_legenda(palavras: List[Palavra], mold: Moldura) -> List[Palavra]:
    tam = round(mold.W * 0.058)
    max_linha = max(14, int(mold.jw * 0.90 / (0.60 * tam)))
    return montar_blocos(palavras, max_linha)


def gerar_ass(blocos: List[Palavra], mold: Moldura, destino: Path, familia: str, cfg: Config) -> bool:
    tam = round(mold.W * 0.058)                         # ~63 px em 1080 de largura
    if not blocos:
        return False
    margem_lr = mold.jx + 24
    margem_v = mold.H - (mold.jy + mold.jh) + round(mold.H * 0.035)   # logo acima do fim da janela
    alinhamento = {"superior": 8, "central": 5}.get(cfg.posicao_legenda, 2)
    if alinhamento == 8:
        margem_v = mold.jy + round(mold.H * 0.035)
    cor = cfg.cor_legenda.lstrip("#")
    primaria = "&H00" + cor[4:6] + cor[2:4] + cor[:2]
    contorno = max(3, round(tam * 0.09))
    linhas = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {mold.W}", f"PlayResY: {mold.H}",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,{familia},{tam},{primaria},{primaria},&H00000000,&H64000000,-1,0,0,0,"
        f"100,100,0,0,1,{contorno},2,{alinhamento},{margem_lr},{margem_lr},{margem_v},1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for ini, fim, texto in blocos:
        linhas.append(f"Dialogue: 0,{_t_ass(ini)},{_t_ass(fim)},Default,,0,0,0,,{texto}")
    destino.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return True


class Transcritor:
    """Transcreve no idioma falado com o Whisper."""

    def __init__(self, modelo: str, log: Log, idioma="auto"):
        try:
            from faster_whisper import WhisperModel  # type: ignore
        except ImportError:
            raise ErroFatal(
                tr("Falta o componente da legenda automatica (faster-whisper). Rode o Iniciar_Windows.bat de novo ou: pip install faster-whisper"))
        self._WhisperModel = WhisperModel
        # Os modelos mais antigos do Whisper não possuem o token para cantonês.
        self.nome = "large-v3" if idioma == "yue" else modelo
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
        self.log(tr("Carregando modelo de legenda '{p1}' ({p2})... na primeira vez ele e baixado da internet (pode demorar).", p1=self.nome, p2=tr('placa de video') if dev == 'cuda' else tr('processador')))
        try:
            self.modelo = self._WhisperModel(self.nome, device=dev, compute_type=comp,
                                             cpu_threads=min(os.cpu_count() or 4, 16))
        except Exception:
            if dev == "cuda":
                return self._carregar("cpu")
            raise
        self.dev = dev

    def transcrever(self, caminho: Path, idioma="auto") -> List[Palavra]:
        def uma_vez() -> List[Palavra]:
            segs, info = self.modelo.transcribe(
                str(caminho), language=None if idioma == "auto" else idioma, task="transcribe", beam_size=5,
                word_timestamps=True, vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 400},
                condition_on_previous_text=False)
            if idioma == "auto":
                nome_idioma = idiomas.idiomas_legenda().get(info.language, info.language)
                self.log(tr("Idioma detectado: {p1}", p1=nome_idioma))
            palavras: List[Palavra] = []
            for s in segs:
                if not s.words and s.text.strip():
                    palavras.append((float(s.start), float(s.end), s.text.strip()))
                for w in (s.words or []):
                    t = w.word.strip()
                    if t:
                        palavras.append((float(w.start), float(w.end), t))
            return palavras

        try:
            return uma_vez()
        except Exception as e:
            if self.dev == "cuda":
                self.log(tr("A placa de video falhou na legenda ({p1}); continuando pelo processador.", p1=e))
                self._carregar("cpu")
                return uma_vez()
            raise


# --------------------------------------------------------------------------
# Processamento de um video
# --------------------------------------------------------------------------
def montar_filtro(cfg: Config, caps: dict, info: Info, mold: Moldura, tem_ass: bool,
                  ajuste=(100, 0, 0)) -> str:
    pre = ""
    if info.hdr and caps.get("zscale"):
        pre = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
               "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,")
    elif info.matriz601:
        pre = "scale=in_color_matrix=bt601:out_color_matrix=bt709,"

    zoom, x, y = ajuste
    zoom, x, y = max(100, min(250, int(zoom))), max(-100, min(100, int(x))), max(-100, min(100, int(y)))
    desl_x, desl_y = (100 - x) / 200, (100 - y) / 200
    if modo_efetivo(cfg.modo, info) == "ajustar":
        frente_w, frente_h = (d if zoom == 100 else max(2, round(d * zoom / 200) * 2)
                              for d in (mold.jw, mold.jh))
        f = (f"[0:v]{pre}setsar=1,format=yuv420p,split=2[a][b];"
             f"[a]scale={mold.bw}:{mold.bh}:force_original_aspect_ratio=increase:flags=bicubic,"
             f"crop={mold.bw}:{mold.bh},gblur=sigma=25:steps=2[fundo];"
             f"[b]scale={frente_w}:{frente_h}:force_original_aspect_ratio=decrease:flags=lanczos[frente];"
             f"[fundo][frente]overlay=(W-w)/2+W*{x / 200}:(H-h)/2+H*{y / 200},"
             f"pad={mold.W}:{mold.H}:{mold.bx}:{mold.by}:color=black[base];")
    else:
        escala_w, escala_h = (round(d * zoom / 200) * 2 for d in (mold.bw, mold.bh))
        f = (f"[0:v]{pre}scale={escala_w}:{escala_h}:force_original_aspect_ratio=increase:flags=lanczos,"
             f"crop={mold.bw}:{mold.bh}:(iw-ow)*{desl_x}:(ih-oh)*{desl_y},setsar=1,format=yuv420p,"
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


def buscar_srt(video: Path, idioma: str):
    sufixos = [".srt"]
    if idioma != "auto":
        sufixos.append(f".{idioma}.srt")
    if idioma in ("auto", "pt"):
        sufixos.extend((".pt.srt", ".pt-BR.srt"))
    return next((video.with_suffix(s) for s in dict.fromkeys(sufixos) if video.with_suffix(s).is_file()), None)


def obter_blocos_legenda(cfg, mold, entrada, info, obter_transcritor, log):
    editada = cfg.legendas_editadas.get(str(entrada))
    if editada is not None:
        return ler_blocos_srt(editada)
    srt = buscar_srt(entrada, cfg.idioma_legenda)
    if srt:
        log(tr("   legenda: usando o arquivo {p1}", p1=srt.name))
        return ler_blocos_srt(srt.read_text(encoding="utf-8-sig", errors="replace"))
    if info.tem_audio:
        log(tr("   Legenda: transcrevendo o áudio..."))
        return blocos_legenda(obter_transcritor().transcrever(entrada, cfg.idioma_legenda), mold)
    return []


def processar_video(cfg, ff, caps, mold, gpu, obter_transcritor, entrada: Path, destino: Path,
                    log: Log, on_prog, cancel, duracao_previa=None) -> Tuple[bool, str]:
    info = sondar(ff, entrada)
    if info.largura == 0:
        return False, tr("nao consegui ler o video (arquivo corrompido ou formato nao suportado)")
    if info.hdr and not caps.get("zscale"):
        log(tr("   aviso: video HDR e este FFmpeg nao converte HDR; as cores podem ficar lavadas."))

    tmp = destino.with_name(destino.stem + ".tmp.mp4")
    destino.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="moldura_") as td:
        tdp = Path(td)
        blocos = (obter_blocos_legenda(cfg, mold, entrada, info, obter_transcritor, log)
                  if cfg.legenda or cfg.exportar_srt else [])
        tem_ass = False
        if cfg.legenda and blocos:
            estilo_video = cfg.estilos_editados.get(str(entrada), {})
            legenda_cfg = replace(cfg, **estilo_video)
            familia = (escolher_fonte(tdp, blocos) if legenda_cfg.fonte_legenda == "Automática"
                       else legenda_cfg.fonte_legenda)
            tem_ass = gerar_ass(blocos, mold, tdp / "legenda.ass", familia, legenda_cfg)
        if (cfg.legenda or cfg.exportar_srt) and not blocos:
            log(tr("   legenda: nenhum trecho encontrado."))

        if cfg.modo == "auto":
            w, h = (info.altura, info.largura) if info.rotacao in (90, 270) else (info.largura, info.altura)
            log(tr("   encaixe automatico: {p1} ({p2}x{p3})", p1=tr('video inteiro com fundo desfocado') if modo_efetivo('auto', info) == 'ajustar' else tr('preenchendo a janela'), p2=w, p3=h))
        filtro = montar_filtro(cfg, caps, info, mold, tem_ass, cfg.ajustes.get(str(entrada), (100, 0, 0)))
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
            if duracao_previa is not None:
                cmd[-1:-1] = ["-t", str(duracao_previa)]
            rc, err = executar_ffmpeg(cmd, td, min(info.duracao, duracao_previa or info.duracao), on_prog, cancel)
            if cancel is not None and cancel.is_set():
                break
            if rc == 0 and tmp.exists() and tmp.stat().st_size > 0:
                if cfg.exportar_srt and blocos:
                    srt_final = destino.with_suffix(".srt")
                    # Evita sobrescrever o SRT de entrada se as duas pastas coincidirem.
                    if srt_final.resolve() == entrada.with_suffix(".srt").resolve():
                        srt_final = destino.with_suffix(".moldurama.srt")
                    srt_tmp = srt_final.with_suffix(".srt.tmp")
                    try:
                        srt_tmp.write_text(escrever_srt(blocos), encoding="utf-8")
                        os.replace(tmp, destino)
                        os.replace(srt_tmp, srt_final)
                    finally:
                        srt_tmp.unlink(missing_ok=True)
                else:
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
    return False, ultimo_erro or tr("erro desconhecido do FFmpeg")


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
               on_tempo=None, decidir=None, on_item=None) -> Resumo:
    """Processa o lote.

    on_tempo(decorrido_s, restante_s_ou_None, fracao_0_a_1): tempos do lote (a previsao pesa os
        videos pelo tamanho do arquivo).
    decidir(lista_de_nomes) -> (acao, escolhidos): chamado quando ja existem videos editados;
        acao = "pular" | "refazer" | "selecionados" | "cancelar".
    """
    t0 = time.time()
    R = Resumo()
    arquivo = None
    if cfg.arquivo_entrada is not None:
        if not cfg.arquivo_entrada.strip():
            raise ValueError(tr("Selecione um arquivo de vídeo."))
        arquivo = Path(cfg.arquivo_entrada.strip().strip('"')).expanduser().resolve()
        if not arquivo.is_file() or arquivo.suffix.lower() not in EXTENSOES:
            raise ValueError(tr("Arquivo de vídeo inválido ou não encontrado: {p1}", p1=arquivo))
        entrada = arquivo.parent
    else:
        entrada = Path(cfg.entrada.strip().strip('"')).expanduser().resolve()
        if not entrada.is_dir():
            raise ValueError(tr("A pasta dos videos nao existe: {p1}", p1=entrada))
    saida = (Path(cfg.saida.strip().strip('"')).expanduser().resolve() if cfg.saida.strip()
             else entrada / NOME_PASTA_SAIDA)
    saida.mkdir(parents=True, exist_ok=True)
    R.saida = str(saida)
    limite = None if cfg.limite is None else max(1, min(LIMITE_MAXIMO, int(cfg.limite)))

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
        log2(f"=== Moldurama {VERSAO} - {time.strftime('%d/%m/%Y %H:%M')} ===")
        ff, caps = escolher_ffmpeg(cfg.legenda)
        log2(f"FFmpeg {caps['versao']} ({ff})")
        gpu = detectar_gpu(ff, caps, log2) if cfg.gpu else None

        with tempfile.TemporaryDirectory(prefix="moldura_png_") as pasta_png:
            mold = preparar_moldura(Path(cfg.moldura.strip().strip('"')).expanduser().resolve(),
                                    cfg.largura, Path(pasta_png), log2)

            # limpa restos de execucoes interrompidas
            if arquivo is None:
                for velho in saida.rglob("*.tmp.mp4"):
                    try:
                        velho.unlink()
                    except OSError:
                        pass

            videos = [arquivo] if arquivo is not None else listar_videos(entrada, cfg.subpastas, saida)
            usados = set()
            itens = []  # (video, destino, nome na lista, ja_editado)
            somente = set(cfg.somente_videos) if cfg.somente_videos is not None else None
            for v in videos:
                rel = v.relative_to(entrada) if cfg.subpastas else Path(v.name)
                dest = saida / rel.with_suffix(".mp4")
                if arquivo is not None and dest.resolve() == arquivo:
                    dest = dest.with_name(f"{dest.stem} (Moldurama).mp4")
                if dest in usados:
                    dest = dest.with_name(f"{dest.stem} ({v.suffix.lower().lstrip('.')}).mp4")
                usados.add(dest)
                if somente is not None and str(v) not in somente:
                    continue
                try:
                    ja = dest.is_file() and dest.stat().st_size > 0
                except OSError:
                    ja = False
                itens.append((v, dest, rel.as_posix(), ja))
                if on_item:
                    on_item(v, "Pendente", "")
            existentes = [nome for _, _, nome, ja in itens if ja]

            acao, escolhidos = "refazer", set()
            if existentes:
                politica = "refazer" if cfg.sobrescrever else cfg.existentes
                log2(tr("{p1} video(s) desta pasta ja foram editados antes (ja existem em '{p2}').", p1=len(existentes), p2=saida.name))
                if politica == "perguntar" and decidir is not None:
                    acao, esc = decidir(list(existentes))
                    escolhidos = set(esc or [])
                elif politica == "refazer":
                    acao = "refazer"
                else:
                    acao = "pular"
                    if politica == "perguntar":
                        log2(tr("   (nao ha como perguntar agora: os ja editados serao pulados; use --existentes refazer para refazer)"))
                if acao == "cancelar":
                    R.cancelado = True
                    log2(tr("Cancelado por voce antes de comecar: nada foi alterado."))
                    return R
                if acao == "pular":
                    log2(tr("   -> pulando os ja editados; so os novos serao feitos."))
                elif acao == "refazer":
                    log2(tr("   -> refazendo os ja editados (o arquivo antigo so e trocado quando o novo ficar pronto)."))
                else:
                    log2(tr("   -> refazendo {p1} dos {p2} ja editados; os outros serao pulados.", p1=len(escolhidos), p2=len(existentes)))

            pend: List[Tuple[Path, Path]] = []
            for v, dest, nome, ja in itens:
                if (not ja) or acao == "refazer" or (acao == "selecionados" and nome in escolhidos):
                    pend.append((v, dest))
                else:
                    R.puladas += 1
                    if on_item:
                        on_item(v, "Pulado", "")
            lote = pend[:limite]
            R.restantes = len(pend) - len(lote)
            log2(tr("Videos encontrados: {p1} | ja editados e pulados: {p2} | nesta execucao: {p3} | sobram para a proxima: {p4}", p1=len(videos), p2=R.puladas, p3=len(lote), p4=R.restantes))
            if not lote:
                log2(tr("Nada para fazer."))
                return R

            try:
                livre = shutil.disk_usage(saida).free
                precisa = sum(v.stat().st_size for v, _ in lote) * 1.3
                if livre < precisa:
                    log2(tr("AVISO: pouco espaco livre no disco ({p1} GB livres; estimativa de uso {p2} GB).", p1=format(livre / 1e9, '.1f'), p2=format(precisa / 1e9, '.1f')))
            except OSError:
                pass

            estado = {}

            def obter_transcritor():  # so carrega o modelo quando algum video precisar
                if "t" not in estado:
                    estado["t"] = Transcritor(cfg.modelo, log2, cfg.idioma_legenda)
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
                if on_item:
                    on_item(v, "Processando", "")
                log2(f"[{i}/{len(lote)}] {v.name}")
                try:
                    ok, erro = processar_video(cfg, ff, caps, mold, gpu, obter_transcritor, v, dest,
                                               log2, fazer_prog(i - 1), cancel)
                except ErroFatal as e:
                    if on_item:
                        on_item(v, "Falhou", str(e))
                    raise
                except Exception as e:  # um video com problema nao derruba o lote
                    ok, erro = False, f"{type(e).__name__}: {e}"
                if ok:
                    if on_item:
                        on_item(v, "Concluído", "")
                    R.ok += 1
                    feito += pesos[i - 1]
                    dec, rest, f = tempos(0.0, i - 1)
                    extra = tr(" | restante ~{p1}", p1=_hms(rest)) if (rest is not None and i < len(lote)) else ""
                    log2(tr("   pronto em {p1} | decorrido {p2}{p3} | {p4}% do lote", p1=_fmt_tempo(time.time() - ti), p2=_hms(dec), p3=extra, p4=format(f * 100, '.0f')))
                    if on_tempo:
                        on_tempo(dec, rest, f)
                elif erro == "cancelado":
                    if on_item:
                        on_item(v, "Cancelado", "")
                    R.cancelado = True
                    log2(tr("   cancelado."))
                    break
                else:
                    if on_item:
                        on_item(v, "Falhou", erro)
                    feito += pesos[i - 1]
                    R.falhas.append((v.name, erro))
                    log2(tr("   FALHOU: {p1}", p1=erro.splitlines()[-1] if erro else tr('erro')))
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
        log2(tr("Concluidos: {p1} | Falhas: {p2} | Tempo: {p3}", p1=R.ok, p2=len(R.falhas), p3=_fmt_tempo(R.segundos))
             + (tr(" | CANCELADO") if R.cancelado else ""))
        for nome, e in R.falhas:
            log2(tr("  falhou: {p1} -> {p2}", p1=nome, p2=e.splitlines()[-1] if e else ''))
        if R.restantes and not R.cancelado:
            log2(tr("Ainda faltam {p1} videos: rode de novo para fazer o proximo lote.", p1=R.restantes))
        log2(tr("Videos prontos em: {p1}", p1=saida))
        return R
    finally:
        if arq_log:
            arq_log.close()


# --------------------------------------------------------------------------
# Interface grafica
# --------------------------------------------------------------------------
def abrir_gui(cfg0: Config):
    import tkinter as tk
    from tkinter import colorchooser, filedialog, messagebox, ttk
    from PIL import Image, ImageOps, ImageTk
    from visual_moldurama import criar_estilo_xp, renderizar_tema

    try:  # nitidez em telas com escala no Windows
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # type: ignore[attr-defined]
    except Exception:
        pass

    root = tk.Tk()
    root.title("Moldurama")
    arquivo_icone = AQUI / "moldurama.ico"
    if os.name == "nt":
        root.iconbitmap(default=str(arquivo_icone))
        root.iconbitmap(str(arquivo_icone))
    else:
        with Image.open(arquivo_icone) as figura:
            icone = ImageTk.PhotoImage(figura, master=root)
        root.iconphoto(True, icone)
    root.geometry("900x840")
    root.minsize(780, 700)

    # Fundo, painel, texto, texto secundário, campo, destaque e texto do destaque.
    temas = {
        "Padrão": (None, ("#F1F4F8", "#2C3D55", "#203044", "#506177", "#FFFFFF", "#265BB1", "#FFFFFF")),
        "Windows XP": ("windows-xp.png", ("#ECE9DA", "#1057CC", "#1C3150", "#495B72", "#FFFFFF", "#267036", "#FFFFFF")),
        "Futurista": (None, ("#101923", "#1A2A3A", "#E1F3FF", "#A2BACB", "#172532", "#55E5EB", "#10242B")),
        "Super Irmã Dora": ("dora.webp", ("#301423", "#51182C", "#FFF0E5", "#E8BBB8", "#411A29", "#FFBB61", "#351211")),
        "Irmã Dora": ("neide.webp", ("#FFF0F6", "#A71D57", "#3F1E33", "#6C3D58", "#FFFAFD", "#0A6849", "#FFFFFF")),
        "Galo Cego": ("galo.webp", ("#F6E9DB", "#7B3D28", "#442B23", "#654939", "#FFFAF3", "#8E452D", "#FFFFFF")),
        "Lula": ("lula.webp", ("#EDECE9", "#333332", "#232323", "#54514D", "#FAFAF8", "#9C282D", "#FFFFFF")),
        "Mito": ("mito.webp", ("#ECF3E3", "#18533D", "#16372B", "#405C50", "#FBFDF7", "#1B6745", "#FFFFFF")),
        "Siqueira Jr.": ("siqueira.webp", ("#EEEAF1", "#45334B", "#282031", "#565062", "#FCFAFF", "#5C3D68", "#FFFFFF")),
    }
    pasta_config = idiomas.pasta_configuracao()
    arquivo_tema = pasta_config / "tema.txt"
    arquivo_ferramentas = pasta_config / "ferramentas.json"
    erro_atualizacao = pasta_config / "atualizacao-erro.txt"
    verificador = None
    try:
        ferramentas_salvas = json.loads(arquivo_ferramentas.read_text(encoding="utf-8"))
        if not isinstance(ferramentas_salvas, dict):
            ferramentas_salvas = {}
    except (OSError, ValueError):
        ferramentas_salvas = {}
    presets = ferramentas_salvas.get("presets", {})
    ajustes = ferramentas_salvas.get("ajustes", {})
    editadas = ferramentas_salvas.get("legendas", {})
    estilos_editados = ferramentas_salvas.get("estilos_legenda", {})
    historico_fila = {}
    ultima_config = None
    pasta_previas = tempfile.TemporaryDirectory(prefix="moldurama_previas_", ignore_cleanup_errors=True)
    try:
        tema_salvo = arquivo_tema.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        tema_salvo = "Padrão"
    if tema_salvo == "Dona Neide":
        tema_salvo = "Irmã Dora"
    v_tema = tk.StringVar(value=tema_salvo if tema_salvo in temas else "Padrão")
    nomes_temas = {tr("Padrão"): "Padrão", "Windows XP": "Windows XP", tr("Futurista"): "Futurista",
                   **{nome: nome for nome in list(temas)[3:]}}
    v_tema_exibido = tk.StringVar(value=next(k for k, v in nomes_temas.items() if v == v_tema.get()))
    config_proxima = None
    estilo = ttk.Style(root)
    estilo.theme_create("moldurama", parent="clam")
    root.imagens_estilo_xp = criar_estilo_xp(estilo, root)

    opcoes_originais = {
        "modo": {"Automático (em pé preenche a janela; deitado aparece inteiro)": "auto",
                 "Sempre preencher a janela (corta um pouco as bordas)": "preencher",
                 "Sempre mostrar o vídeo inteiro (fundo desfocado nas sobras)": "ajustar"},
        "qualidade": {"Alta - recomendada (praticamente sem perda)": "alta",
                      "Máxima (arquivo maior e mais lento)": "maxima", "Rápida (qualidade boa, bem mais rápido)": "rapida"},
        "resolucao": {"1080 x 1920  (padrão do Shorts)": 1080, "1440 x 2560": 1440, "2160 x 3840  (4K)": 2160},
        "modelo": {"small - equilibrado (recomendado)": "small", "base - mais rápido, menos preciso": "base",
                   "medium - mais preciso, mais lento": "medium", "tiny": "tiny", "large-v3": "large-v3"},
    }
    opcoes_traduzidas = {chave: {tr(rotulo): valor for rotulo, valor in originais.items()}
                         for chave, originais in opcoes_originais.items()}
    MODOS, QUALS, RESOS, MODELOS = (opcoes_traduzidas[k] for k in ("modo", "qualidade", "resolucao", "modelo"))
    opcoes_legenda = {tr("Detectar automaticamente"): "auto",
                     **{f"{nome} [{codigo}]": codigo
                        for codigo, nome in sorted(idiomas.idiomas_legenda().items(), key=lambda item: item[1])}}

    def nome_opcao(opcoes, codigo):
        return next((nome for nome, valor in opcoes.items() if valor == codigo), next(iter(opcoes)))

    origens = {tr("Pasta inteira"): "pasta", tr("Um vídeo"): "arquivo"}
    origem_atual = "arquivo" if cfg0.arquivo_entrada is not None else "pasta"
    v_origem = tk.StringVar(value=nome_opcao(origens, origem_atual))
    caminhos_origem = {"pasta": (cfg0.entrada, ""), "arquivo": (cfg0.arquivo_entrada or "", "")}
    v_entrada = tk.StringVar(value=caminhos_origem[origem_atual][0])
    v_saida = tk.StringVar(value=cfg0.saida)
    v_moldura = tk.StringVar(value=cfg0.moldura)
    v_limite = tk.IntVar(value=cfg0.limite or LIMITE_MAXIMO)
    v_limitar = tk.BooleanVar(value=cfg0.limite is not None)
    v_modo = tk.StringVar(value=nome_opcao(MODOS, cfg0.modo))
    v_qual = tk.StringVar(value=nome_opcao(QUALS, cfg0.qualidade))
    v_reso = tk.StringVar(value=nome_opcao(RESOS, cfg0.largura))
    v_modelo = tk.StringVar(value=nome_opcao(MODELOS, cfg0.modelo))
    idioma_legenda = idiomas.ler_preferencia("idioma-legenda.txt", cfg0.idioma_legenda)
    v_idioma_legenda = tk.StringVar(value=nome_opcao(opcoes_legenda, idioma_legenda))
    v_legenda = tk.BooleanVar(value=cfg0.legenda)
    v_srt = tk.BooleanVar(value=cfg0.exportar_srt)
    v_fonte = tk.StringVar(value=cfg0.fonte_legenda)
    v_cor = tk.StringVar(value=cfg0.cor_legenda)
    v_posicao = tk.StringVar(value=cfg0.posicao_legenda.capitalize())
    v_gpu = tk.BooleanVar(value=cfg0.gpu)
    v_sub = tk.BooleanVar(value=cfg0.subpastas)

    fila: "queue.Queue" = queue.Queue()
    cancel = threading.Event()
    estado_t = {"ativo": False, "dec": 0.0, "rest": None, "frac": 0.0, "t_msg": 0.0}

    topo = ttk.Frame(root, padding=(12, 9), style="Topo.TFrame")
    topo.pack(fill="x")
    ttk.Label(topo, text=tr("Tema"), style="Topo.TLabel").pack(side="left", padx=(0, 8))
    seletor_tema = ttk.Combobox(topo, textvariable=v_tema_exibido, values=list(nomes_temas),
                                state="readonly", width=21)
    seletor_tema.pack(side="left")
    bot_ferramentas = ttk.Menubutton(topo, text=tr("Ferramentas"))
    menu_ferramentas = tk.Menu(bot_ferramentas, tearoff=False)
    bot_ferramentas.configure(menu=menu_ferramentas)
    bot_ferramentas.pack(side="right")
    bot_idioma = ttk.Menubutton(topo, text=tr("Idioma da interface"))
    menu_idioma = tk.Menu(bot_idioma, tearoff=False)
    bot_idioma.configure(menu=menu_idioma)
    bot_idioma.pack(side="right", padx=8)
    linha_topo = ttk.Frame(root, height=3, style="LinhaTopo.TFrame")

    corpo = ttk.Frame(root)
    corpo.pack(fill="both", expand=True)
    corpo.columnconfigure(1, weight=1)
    corpo.rowconfigure(1, weight=1)
    fundo_tema = tk.Canvas(corpo, width=1, height=1, highlightthickness=0, borderwidth=0)
    fundo_tema.grid(row=0, column=0, columnspan=2, sticky="nsew")
    imagem_fundo = fundo_tema.create_image(0, 0, anchor="nw")
    main = ttk.Frame(corpo, padding=(14, 11), style="Formulario.TFrame")
    main.grid(row=0, column=1, sticky="nsew", padx=14, pady=14)
    main.columnconfigure(1, weight=1)
    registros = ttk.Frame(corpo, padding=(14, 8, 14, 10))
    registros.grid(row=1, column=0, columnspan=2, sticky="nsew")
    registros.columnconfigure(0, weight=1)
    registros.rowconfigure(4, weight=1)

    def linha_pasta(r, rotulo, var, comando):
        label = ttk.Label(main, text=rotulo)
        label.grid(row=r, column=0, sticky="w", pady=3)
        ttk.Entry(main, textvariable=var).grid(row=r, column=1, sticky="ew", padx=6, pady=3)
        ttk.Button(main, text=tr("Escolher..."), command=comando).grid(row=r, column=2, pady=3)
        return label

    def pasta_da_origem():
        caminho = Path(v_entrada.get().strip().strip('"')).expanduser()
        return caminho.parent if origem_atual == "arquivo" else caminho

    def esc_entrada():
        if origem_atual == "arquivo":
            p = escolher_video()
        else:
            p = filedialog.askdirectory(title=tr("Pasta com os vídeos"), initialdir=v_entrada.get() or None)
        if p:
            v_entrada.set(os.path.normpath(p))
            v_saida.set(str(pasta_da_origem() / NOME_PASTA_SAIDA))

    def esc_saida():
        p = filedialog.askdirectory(title=tr("Pasta onde salvar os vídeos prontos"))
        if p:
            v_saida.set(os.path.normpath(p))

    def esc_moldura():
        p = filedialog.askopenfilename(title=tr("Moldura (PNG)"), filetypes=[(tr("Imagem"), "*.png *.webp *.jpg *.jpeg")])
        if p:
            v_moldura.set(os.path.normpath(p))

    def combo(r, rotulo, var, valores):
        ttk.Label(main, text=rotulo).grid(row=r, column=0, sticky="w", pady=3)
        campo = ttk.Combobox(main, textvariable=var, values=list(valores), state="readonly")
        campo.grid(row=r, column=1, columnspan=2, sticky="ew", padx=6, pady=3)
        return campo

    campo_origem = combo(0, tr("Processar:"), v_origem, origens)
    label_entrada = linha_pasta(1, "", v_entrada, esc_entrada)
    linha_pasta(2, tr("Salvar em:"), v_saida, esc_saida)
    linha_pasta(3, tr("Moldura (PNG):"), v_moldura, esc_moldura)
    combo(4, tr("Encaixe do vídeo:"), v_modo, MODOS)
    combo(5, tr("Qualidade:"), v_qual, QUALS)
    combo(6, tr("Resolução final:"), v_reso, RESOS)

    check_limite = ttk.Checkbutton(main, text=tr("Limitar vídeos por execução"), variable=v_limitar)
    check_limite.grid(row=7, column=0, sticky="w", pady=3)
    controle_limite = ttk.Spinbox(main, from_=1, to=LIMITE_MAXIMO, textvariable=v_limite, width=8)
    controle_limite.grid(row=7, column=1, sticky="w", padx=6, pady=3)

    ttk.Separator(main).grid(row=8, column=0, columnspan=3, sticky="ew", pady=8)
    ttk.Checkbutton(main, text=tr("Adicionar legendas automaticamente"),
                    variable=v_legenda).grid(row=9, column=0, columnspan=3, sticky="w")
    campo_idioma_legenda = combo(10, tr("Idioma do áudio:"), v_idioma_legenda, opcoes_legenda)

    def salvar_idioma_legenda(_evento):
        try:
            idiomas.salvar_preferencia("idioma-legenda.txt", opcoes_legenda[v_idioma_legenda.get()])
        except OSError as e:
            escreve(str(e))

    campo_idioma_legenda.bind("<<ComboboxSelected>>", salvar_idioma_legenda)
    combo(11, tr("Modelo da legenda:"), v_modelo, MODELOS)
    ttk.Checkbutton(main, text=tr("Acelerar com a placa de vídeo, se disponível"),
                    variable=v_gpu).grid(row=12, column=0, columnspan=3, sticky="w", pady=(6, 0))
    check_subpastas = ttk.Checkbutton(main, text=tr("Incluir vídeos das subpastas"), variable=v_sub)
    check_subpastas.grid(row=13, column=0, columnspan=3, sticky="w")

    def ajustar_controle_limite():
        controle_limite.state(["!disabled" if origem_atual == "pasta" and v_limitar.get() else "disabled"])

    def mostrar_origem(_evento=None):
        nonlocal origem_atual
        nova_origem = origens[v_origem.get()]
        if nova_origem != origem_atual:
            caminhos_origem[origem_atual] = (v_entrada.get(), v_saida.get())
            origem_atual = nova_origem
            caminho, destino = caminhos_origem[origem_atual]
            v_entrada.set(caminho)
            v_saida.set(destino)
        pasta = origem_atual == "pasta"
        label_entrada.configure(text=tr("Pasta dos vídeos:") if pasta else tr("Arquivo de vídeo:"))
        for campo in (check_limite, controle_limite, check_subpastas):
            if pasta:
                campo.grid()
            else:
                campo.grid_remove()
        ajustar_controle_limite()

    check_limite.configure(command=ajustar_controle_limite)
    campo_origem.bind("<<ComboboxSelected>>", mostrar_origem)
    mostrar_origem()
    ttk.Label(main, style="Secundario.TLabel",
              text=tr("Para vídeos já exportados, você pode pular, refazer ou cancelar."),
              wraplength=485).grid(row=14, column=0, columnspan=3, sticky="w", pady=(4, 0))

    botoes = ttk.Frame(main)
    botoes.grid(row=15, column=0, columnspan=3, sticky="ew", pady=10)
    btn_ini = ttk.Button(botoes, text=tr("▶  Iniciar"), style="Destaque.TButton")
    btn_ini.pack(side="left")
    btn_par = ttk.Button(botoes, text=tr("■  Parar"), state="disabled")
    btn_par.pack(side="left", padx=8)
    btn_abrir = ttk.Button(botoes, text=tr("Abrir pasta de saída"))
    btn_abrir.pack(side="right")

    lbl_geral = ttk.Label(registros, text=tr("Pronto para começar."))
    lbl_geral.grid(row=0, column=0, sticky="w")
    lbl_tempo = ttk.Label(registros, text="", font=("Segoe UI", 10, "bold"))
    lbl_tempo.grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 4))
    pb_geral = ttk.Progressbar(registros, maximum=100)
    pb_geral.grid(row=2, column=0, columnspan=2, sticky="ew", pady=2)
    pb_video = ttk.Progressbar(registros, maximum=100)
    pb_video.grid(row=3, column=0, columnspan=2, sticky="ew", pady=2)

    painel_log = ttk.Frame(registros)
    painel_log.grid(row=4, column=0, columnspan=2, sticky="nsew", pady=(8, 0))
    barra_log = ttk.Scrollbar(painel_log)
    barra_log.pack(side="right", fill="y")
    caixa = tk.Canvas(painel_log, width=1, height=112, borderwidth=0, highlightthickness=0,
                      takefocus=True, yscrollincrement=18)
    caixa.pack(side="left", fill="both", expand=True)
    barra_log.configure(command=caixa.yview)
    fundo_log = caixa.create_image(0, 0, anchor="nw")
    linhas_log = []
    fim_log = 8

    def copiar_log(evento=None):
        root.clipboard_clear()
        root.clipboard_append("\n".join(caixa.itemcget(item, "text") for item in linhas_log))
        return "break"

    ttk.Button(registros, text=tr("Copiar log"), command=copiar_log).grid(row=0, column=1, sticky="e")
    caixa.bind("<Control-c>", copiar_log)
    caixa.bind("<Button-1>", lambda evento: caixa.focus_set())
    caixa.bind("<MouseWheel>", lambda evento: caixa.yview_scroll(-int(evento.delta / 120), "units"))
    caixa.bind("<Button-4>", lambda evento: caixa.yview_scroll(-1, "units"))
    caixa.bind("<Button-5>", lambda evento: caixa.yview_scroll(1, "units"))
    caixa.bind("<Prior>", lambda evento: caixa.yview_scroll(-1, "pages"))
    caixa.bind("<Next>", lambda evento: caixa.yview_scroll(1, "pages"))

    def acompanhar_rolagem(inicio, fim):
        barra_log.set(inicio, fim)
        caixa.coords(fundo_log, 0, caixa.canvasy(0))

    caixa.configure(yscrollcommand=acompanhar_rolagem)
    def link_rodape(texto, coluna, lado, comando):
        link = ttk.Label(registros, text=texto, style="Link.TLabel", cursor="hand2", takefocus=True)
        link.grid(row=5, column=coluna, sticky=lado, pady=(8, 0))
        for evento in ("<Button-1>", "<Return>", "<space>"):
            link.bind(evento, lambda _: comando())

    link_rodape(tr("Versão {p1}", p1=VERSAO), 0, "w", lambda: abrir_verificador())
    link_rodape(f"@{INSTAGRAM_AUTOR}", 1, "e", lambda: webbrowser.open(URL_INSTAGRAM, new=2))

    foto_tema = None
    fundo_renderizado = None
    log_renderizado = None

    def desenhar_log():
        nonlocal log_renderizado
        largura, altura = caixa.winfo_width(), caixa.winfo_height()
        if largura < 2 or altura < 2:
            return
        nome = v_tema.get()
        imagem = renderizar_tema(nome, temas[nome][1], foto_tema, (largura, altura), log=True)
        log_renderizado = ImageTk.PhotoImage(imagem, master=root)
        caixa.itemconfigure(fundo_log, image=log_renderizado)
        caixa.coords(fundo_log, 0, caixa.canvasy(0))

    def ajustar_log(evento):
        nonlocal fim_log
        no_fim = caixa.yview()[1] >= 0.999
        fim_log = 8
        for item in linhas_log:
            caixa.coords(item, 10, fim_log)
            caixa.itemconfigure(item, width=max(1, evento.width - 20))
            fim_log = caixa.bbox(item)[3] + 4
        caixa.configure(scrollregion=(0, 0, evento.width, max(evento.height, fim_log + 4)))
        if no_fim:
            caixa.yview_moveto(1)
        desenhar_log()

    caixa.bind("<Configure>", ajustar_log)

    def desenhar_fundo(evento=None):
        nonlocal fundo_renderizado
        nome = v_tema.get()
        largura, altura = fundo_tema.winfo_width(), fundo_tema.winfo_height()
        if largura < 2 or altura < 2:
            return
        desenho = renderizar_tema(nome, temas[nome][1], foto_tema, (largura, altura))
        fundo_renderizado = ImageTk.PhotoImage(desenho, master=root)
        fundo_tema.itemconfigure(imagem_fundo, image=fundo_renderizado)

    def colorir_barra_titulo(cor, borda=None):
        if os.name != "nt" or sys.getwindowsversion().build < 22000:
            return
        import ctypes

        root.update_idletasks()
        janela = ctypes.c_void_p(int(root.wm_frame(), 0))
        # A API do Windows recebe COLORREF no formato 0x00BBGGRR.
        rgb = bytes.fromhex(cor[1:])
        cor_barra = ctypes.c_uint32(int.from_bytes(rgb, "little"))
        cor_borda = ctypes.c_uint32(int.from_bytes(bytes.fromhex(borda[1:]), "little") if borda else 0xFFFFFFFF)
        cor_texto = ctypes.c_uint32(0xFFFFFF)
        dwm = ctypes.windll.dwmapi
        for atributo, valor in ((34, cor_borda), (35, cor_barra), (36, cor_texto)):
            dwm.DwmSetWindowAttribute(janela, atributo, ctypes.byref(valor), ctypes.sizeof(valor))

    def aplicar_tema(evento=None):
        nonlocal foto_tema
        if evento is not None:
            v_tema.set(nomes_temas[v_tema_exibido.get()])
        nome = v_tema.get()
        imagem, cores = temas[nome]
        xp = nome == "Windows XP"
        estilo.theme_use("moldurama-xp" if xp else "moldurama")
        fundo, painel, texto, secundario, campo, destaque, texto_destaque = cores
        estilo.configure(".", background=fundo, foreground=texto, bordercolor=secundario,
                         lightcolor=fundo, darkcolor=fundo, troughcolor=campo,
                         fieldbackground=campo, selectbackground=destaque,
                         selectforeground=texto_destaque)
        estilo.configure("Topo.TFrame", background="#F3F0E3" if xp else painel)
        fonte_topo = {"Windows XP": ("Tahoma", 9, "bold"),
                      "Futurista": ("Consolas", 10, "bold")}.get(nome, ("Segoe UI", 9, "bold"))
        estilo.configure("Topo.TLabel", background="#F3F0E3" if xp else painel,
                         foreground=texto if xp else "#FFFFFF", font=fonte_topo)
        estilo.configure("Secundario.TLabel", foreground=secundario)
        estilo.configure("Link.TLabel", foreground=texto, font=("Segoe UI", 9, "underline"))
        estilo.map("Link.TLabel", foreground=[("focus", destaque)])
        estilo.configure("TButton", background=campo, padding=(8, 4))
        estilo.map("TButton", background=[("active", destaque)],
                   foreground=[("disabled", secundario), ("active", texto_destaque)])
        estilo.configure("Destaque.TButton", background=destaque, foreground=texto_destaque)
        estilo.map("Destaque.TButton", background=[("disabled", campo), ("active", painel)],
                   foreground=[("disabled", secundario), ("active", "#FFFFFF")])
        estilo.map("TCombobox", fieldbackground=[("readonly", campo)],
                   foreground=[("readonly", texto)])
        estilo.configure("TCheckbutton", indicatorbackground=campo, indicatorforeground=texto)
        estilo.configure("Horizontal.TProgressbar", background=destaque,
                         lightcolor=destaque, darkcolor=destaque)
        estilo.configure("Vertical.TScrollbar", background=fundo, troughcolor=campo, arrowcolor=texto)
        menu_ferramentas.configure(background=campo, foreground=texto, activebackground=destaque,
                                   activeforeground=texto_destaque)
        menu_idioma.configure(background=campo, foreground=texto, activebackground=destaque,
                              activeforeground=texto_destaque)
        if xp:
            estilo.configure("LinhaTopo.TFrame", background="#2664C9")
            linha_topo.pack(fill="x", before=corpo)
            estilo.configure("Formulario.TFrame", relief="solid", borderwidth=1, bordercolor="#7699C9")
            estilo.configure("TEntry", bordercolor="#6E93C9", lightcolor=campo, darkcolor="#C4D3EA")
            for classe in ("TCombobox", "TSpinbox"):
                estilo.configure(classe, bordercolor="#6E93C9", lightcolor=campo, darkcolor="#C4D3EA",
                                 background="#DAE7FA", arrowcolor="#235290", arrowsize=13)
            estilo.configure("TButton", font=("Tahoma", 9))
            estilo.configure("Destaque.TButton", font=("Tahoma", 9, "bold"))
            estilo.map("TButton", foreground=[("disabled", "#657084"), ("active", "#183A66")])
            estilo.configure("TMenubutton", background="#EAE8DB", bordercolor="#9BB0D1", arrowcolor="#234B82")
            estilo.map("TMenubutton", background=[("active", "#D8E8F9")])
        else:
            linha_topo.pack_forget()
        caixa.configure(background=campo)
        caixa.itemconfigure("mensagem", fill=texto)

        foto_tema = None
        if imagem:
            with Image.open(AQUI / "temas" / imagem) as foto:
                foto_tema = foto.convert("RGB")
        largura_arte = 228 if nome != "Padrão" else 0
        corpo.columnconfigure(0, minsize=largura_arte)
        fundo_tema.configure(background=fundo)
        colorir_barra_titulo(painel, "#175BCD" if xp else None)
        desenhar_fundo()
        desenhar_log()

        if evento is not None:
            try:
                pasta_config.mkdir(parents=True, exist_ok=True)
                arquivo_tema.write_text(nome, encoding="utf-8")
            except OSError:
                pass

    fundo_tema.bind("<Configure>", desenhar_fundo)
    seletor_tema.bind("<<ComboboxSelected>>", aplicar_tema)
    aplicar_tema()

    def escreve(msg: str):
        nonlocal fim_log
        cor_texto = temas[v_tema.get()][1][2]
        largura, altura = caixa.winfo_width(), caixa.winfo_height()
        item = caixa.create_text(10, fim_log, text=msg, fill=cor_texto, anchor="nw",
                                 width=max(1, largura - 20), font=("Consolas", 9), tags="mensagem")
        linhas_log.append(item)
        fim_log = caixa.bbox(item)[3] + 4
        caixa.configure(scrollregion=(0, 0, largura, max(altura, fim_log + 4)))
        caixa.yview_moveto(1)

    def abrir_saida():
        pasta = v_saida.get().strip() or str(pasta_da_origem() / NOME_PASTA_SAIDA)
        if not os.path.isdir(pasta):
            messagebox.showinfo("Moldurama", tr("A pasta de saída ainda não existe."))
            return
        try:
            if os.name == "nt":
                os.startfile(pasta)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", pasta])
            else:
                subprocess.Popen(["xdg-open", pasta])
        except Exception as e:
            messagebox.showerror("Moldurama", str(e))

    def perguntar_existentes(nomes):
        """Janela: o que fazer com os videos ja editados. Roda na thread da janela."""
        res = {"acao": "cancelar", "sel": []}
        dlg = tk.Toplevel(root)
        dlg.title(tr("Vídeos já editados"))
        dlg.geometry("640x480")
        dlg.transient(root)
        dlg.grab_set()
        ttk.Label(dlg, justify="left", padding=10,
                  text=tr("{p1} vídeo(s) desta pasta já foram editados antes\n(eles já existem na pasta de saída).\nO que você quer fazer com eles?", p1=len(nomes))).pack(anchor="w")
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
                  text=tr("Para refazer só alguns, selecione-os na lista (Ctrl ou Shift) e clique em \"Refazer selecionados\".")).pack(anchor="w")

        def escolher(acao):
            sel = [nomes[i] for i in lista.curselection()]
            if acao == "selecionados" and not sel:
                messagebox.showinfo("Moldurama", tr("Selecione na lista pelo menos um vídeo para refazer."))
                return
            res["acao"], res["sel"] = acao, sel
            dlg.destroy()

        bot = ttk.Frame(dlg, padding=10)
        bot.pack(fill="x")
        ttk.Button(bot, text=tr("Pular os já editados"), command=lambda: escolher("pular")).pack(side="left")
        ttk.Button(bot, text=tr("Refazer todos"), command=lambda: escolher("refazer")).pack(side="left", padx=6)
        ttk.Button(bot, text=tr("Refazer selecionados"), command=lambda: escolher("selecionados")).pack(side="left")
        ttk.Button(bot, text=tr("Cancelar"), command=lambda: escolher("cancelar")).pack(side="right")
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
            restante = tr("calculando...")
            previsao = ""
        else:
            rest = max(0.0, e["rest"] - passou)
            restante = "~" + _hms(rest)
            previsao = tr("   |   Termina por volta de {p1}", p1=time.strftime("%H:%M", time.localtime(agora + rest)))
        lbl_tempo.configure(text=tr("Decorrido: {p1}   |   Restante: {p2}{p3}   |   {p4}% do lote", p1=_hms(dec), p2=restante, p3=previsao, p4=format(e['frac'] * 100, '.0f')))

    def config_atual():
        try:
            limite = int(v_limite.get())
        except Exception:
            limite = LIMITE_MAXIMO
        pasta = origem_atual == "pasta"
        return Config(entrada=v_entrada.get().strip() if pasta else caminhos_origem["pasta"][0],
                     arquivo_entrada=None if pasta else v_entrada.get().strip(), saida=v_saida.get().strip(),
                     moldura=v_moldura.get().strip(),
                     limite=max(1, min(LIMITE_MAXIMO, limite)) if pasta and v_limitar.get() else None,
                     largura=RESOS.get(v_reso.get(), 1080), modo=MODOS.get(v_modo.get(), "auto"),
                     qualidade=QUALS.get(v_qual.get(), "alta"), legenda=bool(v_legenda.get()),
                     modelo=MODELOS.get(v_modelo.get(), "small"), gpu=bool(v_gpu.get()),
                     idioma_legenda=opcoes_legenda[v_idioma_legenda.get()],
                      subpastas=pasta and bool(v_sub.get()), existentes="perguntar",
                      exportar_srt=bool(v_srt.get()), fonte_legenda=v_fonte.get(), cor_legenda=v_cor.get(),
                      posicao_legenda=v_posicao.get().lower(), ajustes=dict(ajustes),
                      legendas_editadas=dict(editadas), estilos_editados=dict(estilos_editados))

    def iniciar(cfg=None):
        nonlocal ultima_config
        if btn_ini.instate(("disabled",)):
            return
        if cfg is None:
            cfg = config_atual()
            historico_fila.clear()
        ultima_config = cfg
        cancel.clear()
        btn_ini.configure(state="disabled")
        btn_par.configure(state="normal")
        pb_geral["value"] = 0
        pb_video["value"] = 0
        estado_t.update(ativo=False, dec=0.0, rest=None, frac=0.0, t_msg=0.0)
        lbl_tempo.configure(text=tr("Preparando..."))

        def trabalho():
            try:
                r = rodar_lote(cfg, log=lambda m: fila.put(("log", m)),
                               on_geral=lambda a, b, n: fila.put(("geral", a, b, n)),
                               on_video=lambda f: fila.put(("video", f)), cancel=cancel,
                               on_tempo=lambda d, r, f: fila.put(("tempo", d, r, f)),
                               decidir=decidir_gui,
                               on_item=lambda *dados: fila.put(("item", *dados)))
                fila.put(("fim", r))
            except Exception as e:
                fila.put(("erro", str(e)))

        threading.Thread(target=trabalho, daemon=True).start()

    def salvar_ferramentas(dlg):
        try:
            pasta_config.mkdir(parents=True, exist_ok=True)
            dados = {"presets": presets, "ajustes": ajustes, "legendas": editadas,
                     "estilos_legenda": estilos_editados}
            with tempfile.NamedTemporaryFile(dir=pasta_config, mode="w", encoding="utf-8",
                                             delete=False) as temporario:
                arquivo = Path(temporario.name)
                json.dump(dados, temporario, ensure_ascii=False, indent=2)
            try:
                arquivo.replace(arquivo_ferramentas)
            finally:
                arquivo.unlink(missing_ok=True)
            return True
        except OSError as e:
            messagebox.showerror(tr("Ferramentas"), str(e), parent=dlg)
            return False

    def abrir_ferramenta(titulo):
        dlg = tk.Toplevel(root)
        dlg.title(titulo)
        dlg.transient(root)
        painel = ttk.Frame(dlg, padding=14)
        painel.pack(fill="both", expand=True)
        return dlg, painel

    def abrir_verificador():
        nonlocal verificador
        if btn_ini.instate(("disabled",)) or any(isinstance(w, tk.Toplevel) for w in root.winfo_children()):
            messagebox.showinfo("Moldurama", tr("Conclua o lote e feche as ferramentas antes de verificar atualizações."),
                                parent=root)
            return
        dlg, painel = abrir_ferramenta(tr("Verificador de atualização"))
        verificador = dlg
        dlg.grab_set()
        dlg.resizable(False, False)
        ttk.Label(painel, text=tr("Versão instalada: {p1}", p1=VERSAO)).pack(anchor="w")
        status = tk.StringVar(value=tr("Consultando o GitHub…"))
        ttk.Label(painel, textvariable=status, wraplength=390, width=48).pack(anchor="w", pady=10)
        barra = ttk.Progressbar(painel, mode="determinate", maximum=100)
        barra.pack(fill="x", pady=(0, 10))
        eventos = queue.Queue()
        cancelar_update = threading.Event()
        em_andamento = True

        def fechar_verificador():
            if em_andamento:
                cancelar_update.set()
                status.set(tr("Cancelando…"))
                botao.state(["disabled"])
            else:
                dlg.destroy()

        botao = ttk.Button(painel, text=tr("Cancelar"), command=fechar_verificador)
        botao.pack(anchor="e")
        dlg.protocol("WM_DELETE_WINDOW", fechar_verificador)

        def tarefa():
            arquivo = None
            try:
                release = atualizador.consultar(VERSAO)
                if cancelar_update.is_set():
                    raise atualizador.Cancelada
                if release is None:
                    eventos.put(("atual",))
                elif os.name != "nt" or not getattr(sys, "frozen", False):
                    eventos.put(("manual", release.versao))
                else:
                    eventos.put(("baixando", release.versao))
                    destino = Path(sys.executable).resolve()
                    arquivo = atualizador.baixar(
                        release, destino.parent, cancelar_update,
                        lambda recebidos, total: eventos.put(("progresso", 100 * recebidos / total)))
                    if cancelar_update.is_set():
                        raise atualizador.Cancelada
                    eventos.put(("pronto", release, arquivo, destino))
                    arquivo = None  # responsabilidade transferida para a interface
            except atualizador.Cancelada:
                eventos.put(("cancelado",))
            except Exception as e:
                eventos.put(("erro", str(e)))
            finally:
                if arquivo is not None:
                    arquivo.unlink(missing_ok=True)

        def mostrar_resultado(mensagem):
            nonlocal em_andamento
            em_andamento = False
            status.set(mensagem)
            botao.configure(text=tr("Fechar"))
            botao.state(["!disabled"])

        def acompanhar():
            while True:
                try:
                    tipo, *dados = eventos.get_nowait()
                except queue.Empty:
                    break
                if tipo == "pronto":
                    release, arquivo, destino = dados
                    if cancelar_update.is_set():
                        arquivo.unlink(missing_ok=True)
                        dlg.destroy()
                        return
                    try:
                        atualizador.aplicar_windows(arquivo, destino, release.sha256, erro_atualizacao, os.getpid())
                    except (OSError, ValueError) as e:
                        arquivo.unlink(missing_ok=True)
                        mostrar_resultado(tr("Não foi possível verificar ou atualizar: {p1}", p1=e))
                    else:
                        dlg.destroy()
                        root.after_cancel(tarefa_ciclo)
                        root.destroy()
                    return
                if tipo == "cancelado" or cancelar_update.is_set() and tipo in ("atual", "manual", "erro"):
                    dlg.destroy()
                    return
                if tipo == "atual":
                    mostrar_resultado(tr("Nenhuma atualização disponível."))
                elif tipo == "manual":
                    mostrar_resultado(tr("Versão {p1} disponível no GitHub. A atualização automática requer o executável do Windows.", p1=dados[0]))
                elif tipo == "baixando" and not cancelar_update.is_set():
                    status.set(tr("Baixando a versão {p1}. O Moldurama será reiniciado.", p1=dados[0]))
                elif tipo == "progresso":
                    barra["value"] = dados[0]
                elif tipo == "erro":
                    mostrar_resultado(tr("Não foi possível verificar ou atualizar: {p1}", p1=dados[0]))
            if em_andamento:
                dlg.after(100, acompanhar)

        threading.Thread(target=tarefa, daemon=True).start()
        dlg.after(100, acompanhar)

    def escolher_video():
        p = filedialog.askopenfilename(parent=root, title=tr("Escolher vídeo"),
                                       initialdir=str(pasta_da_origem()) if v_entrada.get() else None,
                                       filetypes=[(tr("Vídeos"), " ".join("*" + ext for ext in sorted(EXTENSOES)))])
        return Path(p).resolve() if p else None

    def em_segundo_plano(dlg, botao, tarefa, entregar):
        resultado = queue.Queue()
        botao.state(["disabled"])

        def executar():
            try:
                resultado.put((True, tarefa()))
            except Exception as e:
                resultado.put((False, str(e)))

        def conferir():
            if not dlg.winfo_exists():
                return
            try:
                ok, valor = resultado.get_nowait()
            except queue.Empty:
                root.after(100, conferir)
                return
            botao.state(["!disabled"])
            if ok:
                entregar(valor)
            else:
                messagebox.showerror(dlg.title(), valor, parent=dlg)

        threading.Thread(target=executar, daemon=True).start()
        root.after(100, conferir)

    def previa_ajustes():
        video = escolher_video()
        if video is None:
            return
        dlg, painel = abrir_ferramenta(tr("Prévia e enquadramento"))
        dlg.resizable(False, False)
        ttk.Label(painel, text=video.name).pack(anchor="w", pady=(0, 8))
        imagem = tk.Canvas(painel, width=216, height=384, background="#151922", highlightthickness=0)
        imagem.pack(side="left", padx=(0, 16))
        quadro = imagem.create_image(108, 192)
        controles = ttk.Frame(painel)
        controles.pack(side="left", fill="both", expand=True)
        valores = [tk.IntVar(value=v) for v in ajustes.get(str(video), (100, 0, 0))]
        for rotulo, var, menor, maior in zip((tr("Zoom (%)"), tr("Horizontal"), tr("Vertical")),
                                           valores, (100, -100, -100), (250, 100, 100)):
            linha = ttk.Frame(controles)
            linha.pack(fill="x", pady=4)
            ttk.Label(linha, text=rotulo, width=13).pack(side="left")
            ttk.Spinbox(linha, from_=menor, to=maior, textvariable=var, width=6).pack(side="left")
        ttk.Label(controles, text=tr("Arraste a imagem para ajustar a posição."), wraplength=230).pack(anchor="w", pady=8)
        estado = tk.StringVar(value=tr("Gere um clipe de até 5 segundos."))
        ttk.Label(controles, textvariable=estado, wraplength=230).pack(anchor="w", pady=(0, 8))
        clipe = None
        ponto_drag = None

        def posicao():
            try:
                zoom, x, y = (var.get() for var in valores)
                if not (100 <= zoom <= 250 and -100 <= x <= 100 and -100 <= y <= 100):
                    raise ValueError
                return zoom, x, y
            except (ValueError, tk.TclError):
                messagebox.showerror(dlg.title(), tr("Use zoom de 100 a 250 e posição de -100 a 100."), parent=dlg)
                return None

        def arrastar(evento):
            nonlocal ponto_drag
            if ponto_drag is not None:
                x, y = ponto_drag
                valores[1].set(max(-100, min(100, valores[1].get() + round((evento.x - x) * 200 / 216))))
                valores[2].set(max(-100, min(100, valores[2].get() + round((evento.y - y) * 200 / 384))))
                ponto_drag = evento.x, evento.y

        def iniciar_arrasto(evento):
            nonlocal ponto_drag
            if clipe and posicao() is not None:
                ponto_drag = evento.x, evento.y

        def terminar_arrasto(evento):
            nonlocal ponto_drag
            if ponto_drag is not None:
                ponto_drag = None
                if not atualizar.instate(("disabled",)):
                    gerar()

        def gerar():
            valores_atuais = posicao()
            if valores_atuais is None:
                return
            cfg = replace(config_atual(), largura=540, qualidade="rapida", exportar_srt=False)
            cfg.ajustes[str(video)] = valores_atuais
            estado.set(tr("Preparando prévia…"))

            def tarefa():
                pasta = Path(tempfile.mkdtemp(dir=pasta_previas.name))
                ff, caps = escolher_ffmpeg(cfg.legenda)
                mold = preparar_moldura(Path(cfg.moldura).resolve(), cfg.largura, pasta, lambda _: None)
                destino = pasta / "Previa-Moldurama.mp4"
                ok, erro = processar_video(cfg, ff, caps, mold, None,
                                           lambda: Transcritor(cfg.modelo, lambda _: None, cfg.idioma_legenda),
                                           video, destino, lambda _: None, None, None, duracao_previa=5)
                if not ok:
                    raise RuntimeError(erro)
                miniatura = pasta / "quadro.png"
                r = _rodar([ff, "-y", "-i", str(destino), "-frames:v", "1", str(miniatura)])
                if not r or not miniatura.is_file():
                    raise RuntimeError(tr("Não consegui extrair um quadro da prévia."))
                return destino, miniatura

            def mostrar(resultado):
                nonlocal clipe
                clipe, miniatura = resultado
                with Image.open(miniatura) as foto:
                    mostra = ImageOps.contain(foto, (216, 384), Image.Resampling.LANCZOS)
                    imagem.foto = ImageTk.PhotoImage(mostra, master=dlg)
                imagem.itemconfigure(quadro, image=imagem.foto)
                reproduzir.state(["!disabled"])
                estado.set(tr("Prévia pronta. Atualize após mudar o enquadramento."))

            em_segundo_plano(dlg, atualizar, tarefa, mostrar)

        def salvar():
            valores_atuais = posicao()
            if valores_atuais is not None:
                ajustes[str(video)] = valores_atuais
                if salvar_ferramentas(dlg):
                    dlg.destroy()

        def abrir_clipe():
            try:
                if os.name == "nt":
                    os.startfile(clipe)
                else:
                    subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(clipe)])
            except OSError as e:
                messagebox.showerror(dlg.title(), str(e), parent=dlg)

        imagem.bind("<Button-1>", iniciar_arrasto)
        imagem.bind("<B1-Motion>", arrastar)
        imagem.bind("<ButtonRelease-1>", terminar_arrasto)
        atualizar = ttk.Button(controles, text=tr("Gerar / atualizar prévia"), command=gerar)
        atualizar.pack(fill="x", pady=3)
        reproduzir = ttk.Button(controles, text=tr("Reproduzir clipe"), command=abrir_clipe, state="disabled")
        reproduzir.pack(fill="x", pady=3)
        ttk.Button(controles, text=tr("Salvar ajuste deste vídeo"), command=salvar).pack(fill="x", pady=3)
        gerar()

    def gerenciar_presets():
        dlg, painel = abrir_ferramenta(tr("Presets"))
        ttk.Label(painel, text=tr("Nome do preset")).pack(anchor="w")
        nome = tk.StringVar()
        selecao = ttk.Combobox(painel, textvariable=nome, values=list(sorted(presets)), width=32)
        selecao.pack(fill="x", pady=6)
        selecao.focus_set()
        campos = {"moldura": v_moldura, "modo": v_modo, "qualidade": v_qual, "resolucao": v_reso,
                  "legenda": v_legenda, "modelo": v_modelo, "fonte": v_fonte, "cor": v_cor,
                  "posicao": v_posicao, "srt": v_srt, "gpu": v_gpu, "subpastas": v_sub,
                  "idioma_legenda": v_idioma_legenda}
        escolhas = {**opcoes_traduzidas, "idioma_legenda": opcoes_legenda}

        def salvar():
            chave = nome.get().strip()
            if not chave:
                return
            if chave in presets and not messagebox.askyesno(tr("Presets"), tr("Substituir este preset?"), parent=dlg):
                return
            presets[chave] = {k: escolhas[k][var.get()] if k in escolhas else var.get()
                              for k, var in campos.items()}
            if salvar_ferramentas(dlg):
                selecao.configure(values=list(sorted(presets)))
                escreve(tr("Preset salvo: {p1}", p1=chave))

        def carregar():
            chave = nome.get().strip()
            if chave not in presets:
                messagebox.showinfo(tr("Presets"), tr("Selecione um preset salvo."), parent=dlg)
                return
            for k, valor in presets[chave].items():
                if k in campos:
                    if k in escolhas:
                        codigo = opcoes_originais.get(k, {}).get(valor, valor)
                        valor = nome_opcao(escolhas[k], codigo)
                    campos[k].set(valor)
            dlg.destroy()

        ttk.Button(painel, text=tr("Salvar configurações atuais"), command=salvar).pack(fill="x", pady=3)
        ttk.Button(painel, text=tr("Carregar preset"), command=carregar).pack(fill="x", pady=3)

    def editar_legendas():
        video = escolher_video()
        if video is None:
            return
        dlg, painel = abrir_ferramenta(tr("Editor de legendas"))
        dlg.minsize(580, 390)
        ttk.Label(painel, text=video.name).pack(anchor="w")
        ttk.Label(painel, text=tr("Edite os textos e os tempos no formato SRT (hh:mm:ss,mmm).")).pack(anchor="w", pady=(4, 8))
        estilo_legenda = ttk.Frame(painel)
        estilo_legenda.pack(fill="x", pady=(0, 8))
        estilo_video = estilos_editados.get(str(video), {})
        fontes = {tr("Automática"): "Automática", **{f: f for f in ("Arial", "Segoe UI", "Verdana", "Tahoma")}}
        posicoes = {tr("Superior"): "superior", tr("Central"): "central", tr("Inferior"): "inferior"}
        fonte = tk.StringVar(value=nome_opcao(fontes, estilo_video.get("fonte_legenda", v_fonte.get())))
        cor = tk.StringVar(value=estilo_video.get("cor_legenda", v_cor.get()))
        pos = tk.StringVar(value=nome_opcao(posicoes, estilo_video.get("posicao_legenda", v_posicao.get().lower())))
        ttk.Label(estilo_legenda, text=tr("Fonte")).pack(side="left")
        ttk.Combobox(estilo_legenda, textvariable=fonte, state="readonly", width=13,
                     values=list(fontes)).pack(side="left", padx=6)
        ttk.Label(estilo_legenda, text=tr("Posição")).pack(side="left", padx=(6, 0))
        ttk.Combobox(estilo_legenda, textvariable=pos, state="readonly", width=10,
                     values=list(posicoes)).pack(side="left", padx=6)

        def escolher_cor():
            _, valor = colorchooser.askcolor(cor.get(), parent=dlg, title=tr("Cor da legenda"))
            if valor:
                cor.set(valor)

        ttk.Button(estilo_legenda, text=tr("Cor…"), command=escolher_cor).pack(side="left")
        ttk.Label(estilo_legenda, textvariable=cor).pack(side="left", padx=6)
        usar_no_lote = tk.BooleanVar()
        ttk.Checkbutton(painel, text=tr("Usar este estilo como padrão do lote"),
                        variable=usar_no_lote).pack(anchor="w", pady=(0, 8))
        idioma_editor = tk.StringVar(value=v_idioma_legenda.get())
        linha_idioma = ttk.Frame(painel)
        linha_idioma.pack(fill="x", pady=(0, 8))
        ttk.Label(linha_idioma, text=tr("Idioma do áudio:")).pack(side="left", padx=(0, 8))
        ttk.Combobox(linha_idioma, textvariable=idioma_editor, values=list(opcoes_legenda),
                     state="readonly").pack(side="left", fill="x", expand=True)
        acoes = ttk.Frame(painel)
        acoes.pack(side="bottom", fill="x", pady=(8, 0))
        editor = tk.Text(painel, width=72, height=17, undo=True, wrap="word", font=("Consolas", 10))
        editor.configure(background=estilo.lookup("TCombobox", "fieldbackground") or "#FFFFFF",
                         foreground=estilo.lookup("TLabel", "foreground") or "#222222",
                         insertbackground=estilo.lookup("TLabel", "foreground") or "#222222")
        editor.pack(fill="both", expand=True)
        srt = buscar_srt(video, opcoes_legenda[idioma_editor.get()])
        try:
            inicial = editadas.get(str(video))
            if inicial is None and srt:
                inicial = srt.read_text(encoding="utf-8-sig", errors="replace")
            editor.insert("1.0", inicial or "")
            if inicial is None:
                editor.insert("1.0", "1\n00:00:00,000 --> 00:00:02,000\n\n")
        except OSError as e:
            messagebox.showerror(dlg.title(), str(e), parent=dlg)

        def transcrever():
            atual = editor.get("1.0", "end-1c")
            if ler_blocos_srt(atual) and not messagebox.askyesno(
                    dlg.title(), tr("Substituir o conteúdo do editor pela transcrição?"), parent=dlg):
                return
            cfg = config_atual()
            idioma_escolhido = opcoes_legenda[idioma_editor.get()]

            def tarefa():
                ff, _ = escolher_ffmpeg(False)
                info = sondar(ff, video)
                if not info.tem_audio:
                    raise ValueError(tr("Este vídeo não tem faixa de áudio."))
                with tempfile.TemporaryDirectory(prefix="moldurama_srt_") as pasta:
                    mold = preparar_moldura(Path(cfg.moldura).resolve(), cfg.largura, Path(pasta), lambda _: None)
                    palavras = Transcritor(cfg.modelo, lambda _: None, idioma_escolhido).transcrever(
                        video, idioma_escolhido)
                return escrever_srt(blocos_legenda(palavras, mold))

            def mostrar(texto):
                editor.delete("1.0", "end")
                editor.insert("1.0", texto)

            em_segundo_plano(dlg, bot_transcrever, tarefa, mostrar)

        def salvar():
            bruto = editor.get("1.0", "end-1c").strip()
            if bruto and len(ler_blocos_srt(bruto)) != len(re.split(r"\n\s*\n", bruto)):
                messagebox.showwarning(dlg.title(), tr("Revise os tempos e o texto de cada bloco SRT."), parent=dlg)
                return
            editadas[str(video)] = bruto
            estilos_editados[str(video)] = {"fonte_legenda": fontes[fonte.get()], "cor_legenda": cor.get(),
                                           "posicao_legenda": posicoes[pos.get()]}
            if salvar_ferramentas(dlg):
                v_legenda.set(True)
                if usar_no_lote.get():
                    v_fonte.set(fontes[fonte.get()])
                    v_cor.set(cor.get())
                    v_posicao.set(posicoes[pos.get()])
                dlg.destroy()

        bot_transcrever = ttk.Button(acoes, text=tr("Gerar transcrição"), command=transcrever)
        bot_transcrever.pack(side="left")
        ttk.Button(acoes, text=tr("Salvar e aplicar"), command=salvar).pack(side="right")

    def mostrar_fila():
        dlg, painel = abrir_ferramenta(tr("Fila de vídeos"))
        dlg.geometry("720x400")
        rodape = ttk.Frame(painel)
        rodape.pack(side="bottom", fill="x", pady=(8, 0))
        tabela = ttk.Treeview(painel, columns=("estado",), show="tree headings", selectmode="browse")
        tabela.heading("#0", text=tr("Vídeo"))
        tabela.heading("estado", text=tr("Status"))
        tabela.column("estado", width=125, stretch=False)
        barra = ttk.Scrollbar(painel, command=tabela.yview)
        barra.pack(side="right", fill="y")
        tabela.configure(yscrollcommand=barra.set)
        tabela.pack(fill="both", expand=True)
        ids = {}

        def atualizar():
            if not dlg.winfo_exists():
                return
            for caminho in ids.keys() - historico_fila.keys():
                tabela.delete(ids.pop(caminho))
            estados = {"Pendente": tr("Pendente"), "Pulado": tr("Pulado"), "Processando": tr("Processando"),
                       "Concluído": tr("Concluído"), "Cancelado": tr("Cancelado"), "Falhou": tr("Falhou")}
            for caminho, (estado, _) in historico_fila.items():
                rotulo = estados[estado]
                if caminho not in ids:
                    ids[caminho] = tabela.insert("", "end", text=caminho, values=(rotulo,))
                elif tabela.set(ids[caminho], "estado") != rotulo:
                    tabela.set(ids[caminho], "estado", rotulo)
            disponivel = not btn_ini.instate(("disabled",)) and any(
                estado == "Falhou" for estado, _ in historico_fila.values())
            tentar.state(["!disabled" if disponivel else "disabled"])
            root.after(350, atualizar)

        def detalhe(evento):
            item = tabela.identify_row(evento.y)
            for caminho, iid in ids.items():
                if iid == item and historico_fila[caminho][1]:
                    messagebox.showinfo(tr("Detalhe do vídeo"), historico_fila[caminho][1], parent=dlg)
                    break

        def repetir():
            falhas = tuple(caminho for caminho, (estado, _) in historico_fila.items() if estado == "Falhou")
            if ultima_config is not None and falhas:
                iniciar(replace(ultima_config, somente_videos=falhas, existentes="refazer"))

        tentar = ttk.Button(rodape, text=tr("Tentar novamente só as falhas"), command=repetir)
        tentar.pack(side="left")
        tabela.bind("<Double-1>", detalhe)
        atualizar()

    menu_ferramentas.add_command(label=tr("Prévia e ajuste de posição e zoom…"), command=previa_ajustes)
    menu_ferramentas.add_command(label=tr("Presets…"), command=gerenciar_presets)
    menu_ferramentas.add_command(label=tr("Editor de legendas…"), command=editar_legendas)
    menu_ferramentas.add_command(label=tr("Fila de vídeos…"), command=mostrar_fila)
    menu_ferramentas.add_separator()
    menu_ferramentas.add_checkbutton(label=tr("Exportar também em SRT"), variable=v_srt)

    def parar():
        cancel.set()
        btn_par.configure(state="disabled")
        escreve(tr("Parando... o vídeo em andamento será descartado; os que já ficaram prontos continuam salvos."))

    def fim_execucao():
        btn_ini.configure(state="normal")
        btn_par.configure(state="disabled")

    def ciclo():
        nonlocal tarefa_ciclo
        try:
            while True:
                item = fila.get_nowait()
                tipo = item[0]
                if tipo == "log":
                    escreve(item[1])
                elif tipo == "item":
                    _, video, estado, detalhe = item
                    historico_fila[str(video)] = (estado, detalhe)
                elif tipo == "geral":
                    _, feitos, total, nome = item
                    pb_geral["value"] = 100.0 * feitos / max(1, total)
                    lbl_geral.configure(text=tr("Vídeo {p1} de {p2}: {p3}", p1=min(feitos + 1, total), p2=total, p3=nome) if nome
                                        else tr("{p1} de {p2} vídeos processados", p1=feitos, p2=total))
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
                    lbl_tempo.configure(text=(tr("Tempo total: {p1}", p1=_hms(r.segundos)) if r.segundos else ""))
                    fim_execucao()
                    pb_video["value"] = 0
                    msg = tr("Concluídos: {p1}\nFalhas: {p2}\nPulados (já editados): {p3}", p1=r.ok, p2=len(r.falhas), p3=r.puladas)
                    if r.restantes:
                        msg += tr("\nAinda faltam {p1} vídeos - clique em Iniciar de novo para o próximo lote.", p1=r.restantes)
                    if r.cancelado:
                        msg = tr("Cancelado.\n") + msg
                    messagebox.showinfo("Moldurama", msg)
                    try:
                        if registrar_lote_para_instagram(pasta_config, r):
                            webbrowser.open(URL_INSTAGRAM, new=2)
                    except (OSError, sqlite3.Error, webbrowser.Error) as e:
                        escreve(f"Instagram: {e}")
                elif tipo == "erro":
                    estado_t["ativo"] = False
                    fim_execucao()
                    escreve(tr("ERRO: ") + item[1])
                    messagebox.showerror("Moldurama", item[1])
        except queue.Empty:
            pass
        except Exception as e:  # nunca deixa a janela parar de atualizar
            try:
                escreve(tr("(erro interno na janela: {p1})", p1=e))
            except Exception:
                pass
        try:
            atualiza_tempo()
        finally:
            tarefa_ciclo = root.after(150, ciclo)

    def fechar():
        if verificador is not None and verificador.winfo_exists():
            verificador.focus_set()
            return
        if btn_ini["state"] == "disabled":
            if not messagebox.askyesno("Moldurama", tr("Ainda está processando. Parar e sair?")):
                return
            cancel.set()
        root.after_cancel(tarefa_ciclo)
        root.destroy()

    def mudar_idioma(codigo):
        nonlocal config_proxima
        if codigo == idiomas.idioma_atual:
            return
        if btn_ini.instate(("disabled",)) or any(isinstance(w, tk.Toplevel) for w in root.winfo_children()):
            messagebox.showinfo("Moldurama", tr("Conclua o lote e feche as ferramentas antes de mudar o idioma."),
                                parent=root)
            return
        try:
            idiomas.salvar_preferencia("idioma-interface.txt", codigo)
        except OSError as e:
            messagebox.showerror("Moldurama", str(e), parent=root)
            return
        config_proxima = config_atual()
        idiomas.alterar_idioma(codigo)
        root.after_cancel(tarefa_ciclo)
        root.destroy()

    for codigo, nome in idiomas.IDIOMAS_INTERFACE.items():
        menu_idioma.add_command(label=nome, command=lambda c=codigo: mudar_idioma(c))
    btn_ini.configure(command=iniciar)
    btn_par.configure(command=parar)
    btn_abrir.configure(command=abrir_saida)
    root.protocol("WM_DELETE_WINDOW", fechar)
    escreve(tr("Moldurama {p1}. Escolha as pastas e clique em Iniciar.", p1=VERSAO))
    try:
        detalhe_update = erro_atualizacao.read_text(encoding="utf-8")
        erro_atualizacao.unlink()
    except (OSError, UnicodeError):
        pass
    else:
        mensagem_update = tr("Não foi possível aplicar a atualização: {p1}", p1=detalhe_update)
        root.after_idle(lambda: messagebox.showwarning("Moldurama", mensagem_update, parent=root))
    caminho_pronto = Path(os.environ.pop("MOLDURAMA_UPDATE_READY", ""))
    if (getattr(sys, "frozen", False) and caminho_pronto.parent == Path(sys.executable).resolve().parent
            and re.fullmatch(r"\.moldurama-[a-zA-Z0-9_]+\.update\.pronto", caminho_pronto.name)):
        def confirmar_abertura():
            try:
                with caminho_pronto.open("x"):
                    pass
            except OSError:
                pass
        root.after_idle(confirmar_abertura)
    tarefa_ciclo = root.after(150, ciclo)
    root.mainloop()
    return config_proxima


# --------------------------------------------------------------------------
# Linha de comando
# --------------------------------------------------------------------------
def _perguntar(texto: str, padrao: str) -> str:
    r = input(f"{texto} [{padrao}]: ").strip()
    return r or padrao


def decidir_texto(nomes: List[str]):
    """Pergunta no terminal o que fazer com os videos ja editados."""
    print(tr("\n{p1} video(s) ja foram editados antes:", p1=len(nomes)))
    for n in nomes[:15]:
        print("  -", n)
    if len(nomes) > 15:
        print(tr("  ... e mais {p1}", p1=len(nomes) - 15))
    while True:
        r = input(tr("O que fazer? [P]ular os ja editados / [R]efazer todos / [C]ancelar: ")).strip().lower()
        if r[:1] == "p":
            return "pular", []
        if r[:1] == "r":
            return "refazer", []
        if r[:1] == "c":
            return "cancelar", []


def modo_texto(cfg: Config):
    print(tr("Moldurama - modo texto (a janela grafica nao esta disponivel neste computador)"))
    cfg.entrada = _perguntar(tr("Pasta dos videos"), cfg.entrada).strip('"')
    cfg.limite = int(_perguntar(tr("Quantos videos nesta execucao (max 500)"), str(cfg.limite)))
    cfg.legenda = _perguntar(tr("Adicionar legendas? Digite 1 para sim ou 0 para não."), "0").strip() == "1"
    return cfg


def main(argv: Optional[List[str]] = None) -> int:
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass

    argv = list(sys.argv[1:] if argv is None else argv)
    preliminar = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    preliminar.add_argument("--idioma-interface")
    idioma_cli, demais_args = preliminar.parse_known_args(argv)
    idiomas.alterar_idioma(idioma_cli.idioma_interface or idiomas.ler_preferencia("idioma-interface.txt", "pt"))
    p = argparse.ArgumentParser(
        prog="moldura_videos.py", add_help=False,
        description=tr("Coloca videos dentro de uma moldura (Shorts 9:16), em lote, sem perder qualidade."))
    p.add_argument("-h", "--ajuda", "--help", action="help", help=tr("mostra esta ajuda"))
    origem_cli = p.add_mutually_exclusive_group()
    origem_cli.add_argument("-e", "--entrada", help=tr("pasta dos videos (padrao: {p1})", p1=PASTA_PADRAO))
    origem_cli.add_argument("--arquivo", help=tr("processa somente o arquivo de vídeo indicado"))
    p.add_argument("-s", "--saida", help=tr("pasta de saida (padrao: <entrada>\\{p1})", p1=NOME_PASTA_SAIDA))
    p.add_argument("-m", "--moldura", help=tr("imagem PNG da moldura (padrao: moldura.png ao lado do programa)"))
    alcance_cli = p.add_mutually_exclusive_group()
    alcance_cli.add_argument("-n", "--limite", type=int, default=LIMITE_MAXIMO,
                             help=tr("maximo de videos por execucao (ate 500)"))
    alcance_cli.add_argument("--lote-completo", action="store_true", help=tr("processa a pasta inteira sem limite"))
    p.add_argument("--modo", choices=["auto", "preencher", "ajustar"], default="auto",
                   help=tr("auto = videos em pe preenchem a janela e videos deitados aparecem inteiros; preencher = sempre ocupa toda a janela (corta as bordas); ajustar = sempre mostra o video inteiro com fundo desfocado"))
    p.add_argument("--qualidade", choices=list(QUALIDADES), default="alta")
    p.add_argument("--resolucao", type=int, choices=[1080, 1440, 2160], default=1080,
                   help=tr("largura final: 1080 (1080x1920), 1440 ou 2160 (4K)"))
    p._optionals.title = tr("Opções")
    p.add_argument("-l", "--legenda", action="store_true", help=tr("adiciona legendas automaticamente"))
    p.add_argument("--idioma-interface", choices=idiomas.IDIOMAS_INTERFACE,
                   help=tr("idioma da interface do programa"))
    p.add_argument("--idioma-legenda", default="auto", choices=("auto", *idiomas.idiomas_legenda()),
                   help=tr("idioma falado no áudio; auto detecta automaticamente"))
    p.add_argument("--exportar-srt", action="store_true", help=tr("exporta um arquivo de legenda SRT"))
    p.add_argument("--modelo", default="small", choices=["tiny", "base", "small", "medium", "large-v3"],
                   help=tr("modelo do Whisper para a legenda (small = equilibrado)"))
    p.add_argument("--gpu", action="store_true", help=tr("tenta usar a placa de video para codificar"))
    p.add_argument("--subpastas", action="store_true", help=tr("inclui videos das subpastas"))
    p.add_argument("--existentes", choices=["perguntar", "pular", "refazer"], default="perguntar",
                   help=tr("o que fazer com videos ja editados (que ja existem na saida): perguntar (padrao), pular ou refazer"))
    p.add_argument("--sobrescrever", action="store_true", help=tr("o mesmo que --existentes refazer"))
    p.add_argument("--sem-janela", action="store_true", help=tr("nao abrir a janela grafica"))
    args = p.parse_args(argv)

    cfg = Config(entrada=args.entrada or PASTA_PADRAO, arquivo_entrada=args.arquivo, saida=args.saida or "",
                 moldura=args.moldura or str(AQUI / "moldura.png"),
                 limite=None if args.lote_completo else max(1, min(LIMITE_MAXIMO, args.limite)), largura=args.resolucao,
                 modo=args.modo, qualidade=args.qualidade, legenda=args.legenda, modelo=args.modelo,
                 gpu=args.gpu, subpastas=args.subpastas, sobrescrever=args.sobrescrever,
                 existentes=args.existentes, idioma_legenda=args.idioma_legenda, exportar_srt=args.exportar_srt)

    if not demais_args:  # sem argumentos de processamento: janela
        if not Path(cfg.entrada).is_dir():
            cfg.entrada = str(Path.home())
        cfg.saida = str(Path(cfg.entrada) / NOME_PASTA_SAIDA)
        try:
            import tkinter  # noqa: F401
        except ImportError:
            cfg = modo_texto(cfg)
        else:
            cfg.limite = None
            while cfg is not None:
                cfg = abrir_gui(cfg)
            return 0

    cancel = threading.Event()
    try:
        interativo = sys.stdin is not None and sys.stdin.isatty()
        r = rodar_lote(cfg, log=print, cancel=cancel, decidir=decidir_texto if interativo else None)
    except KeyboardInterrupt:
        cancel.set()
        print(tr("\nInterrompido. O que ja ficou pronto foi mantido; rode de novo para continuar."))
        return 130
    except (ValueError, RuntimeError, FileNotFoundError) as e:  # ErroFatal herda de RuntimeError
        print(tr("ERRO: {p1}", p1=e))
        return 2
    return 0 if not r.falhas else 1


if __name__ == "__main__":
    sys.exit(main())
