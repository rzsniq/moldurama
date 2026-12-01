from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

root = Path(SPECPATH)
analysis = Analysis(
    [str(root / "moldura_videos.py")],
    binaries=collect_dynamic_libs("ctranslate2"),
    datas=[
        (str(root / "moldura.png"), "."),
        (str(root / "moldurama.ico"), "."),
        (str(root / "temas"), "temas"),
        (str(root / "idiomas"), "idiomas"),
        (str(root / "LICENSE"), "."),
        (str(root / "TERCEIROS.md"), "."),
        *collect_data_files("faster_whisper"),
        *collect_data_files("huggingface_hub"),
    ],
)
archive = PYZ(analysis.pure)
exe = EXE(
    archive,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name="Moldurama-Windows-x64",
    icon=str(root / "moldurama.ico"),
    console=False,
    upx=False,
)
