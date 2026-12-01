import json
import os
from functools import lru_cache
from pathlib import Path

IDIOMAS_INTERFACE = {
    "pt": "Português (Brasil)", "en": "English", "zh": "简体中文", "es": "Español",
    "ar": "العربية", "hi": "हिन्दी", "bn": "বাংলা", "ms": "Bahasa Melayu",
    "id": "Bahasa Indonesia", "fr": "Français", "ja": "日本語",
    "ru": "Русский", "de": "Deutsch",
}
PASTA_CATALOGOS = Path(__file__).resolve().parent / "idiomas"
idioma_atual = "pt"


def pasta_configuracao():
    return Path(os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME")
                or Path.home() / ".config") / "Moldurama"


def ler_preferencia(nome, padrao):
    try:
        return (pasta_configuracao() / nome).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return padrao


def salvar_preferencia(nome, valor):
    pasta = pasta_configuracao()
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / nome).write_text(valor, encoding="utf-8")


@lru_cache(maxsize=len(IDIOMAS_INTERFACE))
def carregar_catalogo(codigo):
    return json.loads((PASTA_CATALOGOS / f"{codigo}.json").read_text(encoding="utf-8"))


def alterar_idioma(codigo):
    global idioma_atual
    idioma_atual = codigo if codigo in IDIOMAS_INTERFACE else "pt"


def tr(texto, **valores):
    mensagem = (carregar_catalogo(idioma_atual)["mensagens"].get(texto, texto)
                if idioma_atual != "pt" else texto)
    return mensagem.format(**valores) if valores else mensagem


def idiomas_legenda():
    return carregar_catalogo(idioma_atual)["legendas"]
