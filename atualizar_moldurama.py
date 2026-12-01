import hashlib
import hmac
import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

REPOSITORIO = "rzsniq/moldurama"
API_RELEASE = f"https://api.github.com/repos/{REPOSITORIO}/releases/latest"
NOME_ASSET = "Moldurama-Windows-x64.exe"
LIMITE_DOWNLOAD = 512 * 1024 * 1024
HOSTS_ASSET = {"github.com", "release-assets.githubusercontent.com",
               "objects.githubusercontent.com", "github-releases.githubusercontent.com"}


class Cancelada(Exception):
    pass


@dataclass(frozen=True)
class Release:
    versao: str
    url: str
    sha256: str
    tamanho: int


def numeros_versao(versao):
    m = re.fullmatch(r"v?(\d{1,6})\.(\d{1,6})(?:\.(\d{1,6}))?", versao)
    if m is None:
        raise ValueError("Unexpected GitHub release tag")
    return tuple(int(parte or 0) for parte in m.groups())


def _https_em(url, hosts):
    p = urlsplit(url)
    return p.scheme == "https" and p.netloc.lower() in hosts


class RedirectSeguro(HTTPRedirectHandler):
    def __init__(self, hosts):
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _https_em(newurl, self.hosts):
            raise ValueError("Unexpected GitHub redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _abrir(url, hosts, accept):
    if not _https_em(url, hosts):
        raise ValueError("Unexpected GitHub address")
    requisicao = Request(url, headers={"Accept": accept, "User-Agent": "Moldurama/Windows"})
    return build_opener(RedirectSeguro(hosts)).open(requisicao, timeout=18)


def consultar(versao_atual):
    with _abrir(API_RELEASE, {"api.github.com"}, "application/vnd.github+json") as r:
        dados = json.loads(r.read(2 * 1024 * 1024 + 1))
    if not isinstance(dados, dict) or dados.get("draft") or dados.get("prerelease"):
        raise ValueError("Unexpected GitHub release")
    tag = dados.get("tag_name", "")
    if not isinstance(tag, str):
        raise ValueError("Missing GitHub release tag")
    if numeros_versao(tag) <= numeros_versao(versao_atual):
        return None
    prefixo = f"https://github.com/{REPOSITORIO}/releases/download/{tag}/"
    for asset in dados.get("assets", []):
        if asset.get("name") != NOME_ASSET or asset.get("state") != "uploaded":
            continue
        digest = asset.get("digest", "")
        tamanho = asset.get("size")
        if (asset.get("browser_download_url") == prefixo + NOME_ASSET
                and isinstance(digest, str) and re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest)
                and type(tamanho) is int and 0 < tamanho <= LIMITE_DOWNLOAD):
            return Release(tag.lstrip("v"), prefixo + NOME_ASSET, digest[7:].lower(), tamanho)
    raise ValueError("Release missing a verified Windows executable")


def baixar(release, pasta: Path, cancelar, progresso):
    arquivo = None
    try:
        if cancelar.is_set():
            raise Cancelada
        with _abrir(release.url, HOSTS_ASSET, "application/octet-stream") as resposta:
            with tempfile.NamedTemporaryFile(dir=pasta, prefix=".moldurama-", suffix=".update",
                                             delete=False) as destino:
                arquivo = Path(destino.name)
                h = hashlib.sha256()
                recebidos = 0
                while not cancelar.is_set():
                    trecho = resposta.read(1024 * 1024)
                    if not trecho:
                        break
                    recebidos += len(trecho)
                    if recebidos > release.tamanho:
                        raise ValueError("GitHub asset exceeded the stated size")
                    h.update(trecho)
                    destino.write(trecho)
                    progresso(recebidos, release.tamanho)
        if cancelar.is_set():
            raise Cancelada
        if recebidos != release.tamanho or not hmac.compare_digest(h.hexdigest(), release.sha256):
            raise ValueError("GitHub asset SHA-256 verification failed")
        return arquivo
    except Exception:
        if arquivo is not None:
            arquivo.unlink(missing_ok=True)
        raise


# A substituição corre fora do executável PyInstaller para esperar seus dois processos.
SCRIPT_WINDOWS = r"""
& {
    $ErrorActionPreference = 'Stop'
    $exe = $env:MOLDURAMA_UPDATE_EXE
    $download = $env:MOLDURAMA_UPDATE_DOWNLOAD
    $backup = $download + '.anterior'
    $pronto = $download + '.pronto'
    $log = $env:MOLDURAMA_UPDATE_LOG
    $sha = $env:MOLDURAMA_UPDATE_SHA
    $processoAntigo = $env:MOLDURAMA_UPDATE_PID
    $trocado = $false
    function Abrir-App {
        $inicio = [Diagnostics.ProcessStartInfo]::new()
        $inicio.FileName = $exe
        $inicio.WorkingDirectory = [IO.Path]::GetDirectoryName($exe)
        $inicio.UseShellExecute = $false
        [Diagnostics.Process]::Start($inicio)
    }
    try {
        $algoritmo = [Security.Cryptography.SHA256]::Create()
        $fluxo = [IO.File]::OpenRead($download)
        try {
            $calculado = [BitConverter]::ToString($algoritmo.ComputeHash($fluxo)).Replace('-', '')
        } finally {
            $fluxo.Dispose()
            $algoritmo.Dispose()
        }
        if ($calculado -ine $sha) {
            throw 'Update SHA-256 verification failed'
        }
        if ($processoAntigo) {
            $antigo = $null
            try { $antigo = [Diagnostics.Process]::GetProcessById([int]$processoAntigo) } catch [ArgumentException] {}
            if ($antigo -and -not $antigo.WaitForExit(45000)) { throw 'Moldurama did not exit' }
        }
        $fim = [DateTime]::UtcNow.AddSeconds(50)
        while (-not $trocado) {
            try {
                [IO.File]::Replace($download, $exe, $backup)
                $trocado = $true
            } catch {
                if ([DateTime]::UtcNow -gt $fim -or -not [IO.File]::Exists($download) -or -not [IO.File]::Exists($exe)) {
                    throw
                }
                [Threading.Thread]::Sleep(400)
            }
        }
        $env:MOLDURAMA_UPDATE_READY = $pronto
        $app = Abrir-App
        $fim = [DateTime]::UtcNow.AddSeconds(40)
        while (-not [IO.File]::Exists($pronto)) {
            if ($app.WaitForExit(300)) {
                if (-not [IO.File]::Exists($pronto)) {
                    throw ('Updated executable did not open (exit code ' + $app.ExitCode + ')')
                }
                break
            }
            if ([DateTime]::UtcNow -gt $fim) { break }
        }
        if ([IO.File]::Exists($pronto) -and [IO.File]::Exists($backup)) {
            for ($i = 0; $i -lt 10; $i++) {
                try { [IO.File]::Delete($backup); break } catch { [Threading.Thread]::Sleep(300) }
            }
        }
    } catch {
        $erro = $_.Exception.Message
        try {
            if ($trocado -and [IO.File]::Exists($backup)) {
                $falhou = $download + '.falhou'
                [IO.File]::Replace($backup, $exe, $falhou)
                try { [IO.File]::Delete($falhou) } catch {}
            }
        } catch {
            $erro += [Environment]::NewLine + $_.Exception.Message
        }
        try { [IO.File]::WriteAllText($log, $erro) } catch {}
        $env:MOLDURAMA_UPDATE_READY = $null
        if ([IO.File]::Exists($exe)) {
            $null = Abrir-App
        }
        exit 1
    } finally {
        if ([IO.File]::Exists($download)) {
            try { [IO.File]::Delete($download) } catch {}
        }
        if ([IO.File]::Exists($pronto)) {
            try { [IO.File]::Delete($pronto) } catch {}
        }
    }
}
"""


def aplicar_windows(arquivo: Path, destino: Path, sha256: str, log: Path, pid=None):
    if os.name != "nt" or arquivo.parent != destino.parent or arquivo == destino:
        raise ValueError("Incompatible update destination")
    log.parent.mkdir(parents=True, exist_ok=True)
    ambiente = {
        **os.environ,
        "MOLDURAMA_UPDATE_EXE": str(destino),
        "MOLDURAMA_UPDATE_DOWNLOAD": str(arquivo),
        "MOLDURAMA_UPDATE_SHA": sha256,
        "MOLDURAMA_UPDATE_LOG": str(log),
        "MOLDURAMA_UPDATE_PID": str(pid) if pid is not None else "",
    }
    # O novo executável precisa iniciar com seu próprio diretório temporário do PyInstaller.
    ambiente["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    executavel = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    return subprocess.Popen([str(executavel), "-NoProfile", "-NonInteractive", "-Command", SCRIPT_WINDOWS],
                            env=ambiente, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
