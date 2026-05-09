#!/usr/bin/env python3
"""
mp3_repair.py - Detector y reparador de archivos MP3 corruptos
Detecta archivos MP3 dañados, intenta repararlos y elimina los irrecuperables.

Dependencias:
    pip install mutagen tqdm colorama

Herramientas externas opcionales (mejoran la reparación):
    - ffmpeg  (recodificación de archivos dañados)
    - mp3val  (validación y corrección de estructura MP3)
"""

import os
import sys
import struct
import shutil
import subprocess
import tempfile
import argparse
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional
from enum import Enum, auto

try:
    from tqdm import tqdm

    TQDM_AVAILABLE = True
except ImportError:
    TQDM_AVAILABLE = False

try:
    from mutagen.mp3 import MP3, HeaderNotFoundError
    from mutagen import MutagenError

    MUTAGEN_AVAILABLE = True
except ImportError:
    MUTAGEN_AVAILABLE = False

try:
    from colorama import Fore, Style, init as colorama_init

    colorama_init(autoreset=True)
    COLOR = True
except ImportError:
    COLOR = False


# ─── Helpers de color ────────────────────────────────────────────────────────


def green(t):
    return (Fore.GREEN + t + Style.RESET_ALL) if COLOR else t


def red(t):
    return (Fore.RED + t + Style.RESET_ALL) if COLOR else t


def yellow(t):
    return (Fore.YELLOW + t + Style.RESET_ALL) if COLOR else t


def cyan(t):
    return (Fore.CYAN + t + Style.RESET_ALL) if COLOR else t


def bold(t):
    return (Style.BRIGHT + t + Style.RESET_ALL) if COLOR else t


# ─── Constantes MP3 ──────────────────────────────────────────────────────────

MP3_SYNC_BYTES = b"\xff\xfb", b"\xff\xf3", b"\xff\xf2", b"\xff\xe3"
MIN_VALID_SIZE = 128  # bytes mínimos para considerar un MP3 válido
MAX_SILENT_RATIO = 0.98  # si >98% de bytes son 0x00, considerado corrupto


# ─── Resultado de análisis ───────────────────────────────────────────────────


class Status(Enum):
    OK = auto()
    EMPTY = auto()
    TOO_SMALL = auto()
    NO_SYNC = auto()
    HEADER_ERROR = auto()
    DECODE_ERROR = auto()
    MOSTLY_SILENT = auto()
    REPAIRED = auto()
    UNRECOVERABLE = auto()
    DELETED = auto()


@dataclass
class FileResult:
    path: Path
    status: Status
    detail: str = ""
    original_size: int = 0
    repaired_size: int = 0
    error: str = ""


@dataclass
class Summary:
    total: int = 0
    ok: int = 0
    repaired: int = 0
    deleted: int = 0
    unrecoverable: int = 0
    errors: int = 0
    results: list = field(default_factory=list)


# ─── Verificación de herramientas externas ───────────────────────────────────


def check_tool(name: str) -> bool:
    return shutil.which(name) is not None


FFMPEG = check_tool("ffmpeg")
MP3VAL = check_tool("mp3val")


# ─── Análisis básico (sin mutagen) ───────────────────────────────────────────


def has_mp3_sync(data: bytes) -> bool:
    """Comprueba si existe al menos un frame sync válido en los primeros 512 KB."""
    chunk = data[:524288]
    for sync in MP3_SYNC_BYTES:
        if sync in chunk:
            return True
    return False


def is_mostly_silent(data: bytes) -> bool:
    """Detecta si el archivo es mayormente ceros (grabación fallida / truncada)."""
    if not data:
        return True
    zero_count = data.count(b"\x00")
    return (zero_count / len(data)) > MAX_SILENT_RATIO


def basic_check(path: Path) -> tuple[bool, str]:
    """
    Validación rápida por estructura binaria.
    Retorna (es_valido, descripcion).
    """
    try:
        size = path.stat().st_size
        if size == 0:
            return False, "archivo vacío"
        if size < MIN_VALID_SIZE:
            return False, f"demasiado pequeño ({size} bytes)"

        with open(path, "rb") as f:
            header = f.read(10)
            # Saltar tag ID3v2 si existe
            if header[:3] == b"ID3":
                try:
                    tag_size_bytes = header[6:10]
                    tag_size = (
                        (tag_size_bytes[0] & 0x7F) << 21
                        | (tag_size_bytes[1] & 0x7F) << 14
                        | (tag_size_bytes[2] & 0x7F) << 7
                        | (tag_size_bytes[3] & 0x7F)
                    )
                    f.seek(10 + tag_size)
                except Exception:
                    f.seek(0)
            else:
                f.seek(0)

            sample = f.read(65536)

        if is_mostly_silent(sample):
            return False, "contenido mayormente silencioso/ceros"

        if not has_mp3_sync(sample):
            return False, "no se encontró frame sync MP3 válido"

        return True, "OK"

    except PermissionError:
        return False, "sin permisos de lectura"
    except Exception as e:
        return False, f"error de lectura: {e}"


# ─── Análisis con Mutagen ────────────────────────────────────────────────────


def mutagen_check(path: Path) -> tuple[bool, str]:
    """Validación de cabeceras y metadatos con mutagen."""
    if not MUTAGEN_AVAILABLE:
        return True, "mutagen no disponible (saltado)"
    try:
        audio = MP3(str(path))
        if audio.info.length <= 0:
            return False, "duración reportada 0 o negativa"
        return True, f"OK ({audio.info.length:.1f}s, {audio.info.bitrate}bps)"
    except HeaderNotFoundError:
        return False, "cabecera MP3 no encontrada"
    except MutagenError as e:
        return False, f"error mutagen: {e}"
    except Exception as e:
        return False, f"error inesperado: {e}"


# ─── Validación con ffmpeg ───────────────────────────────────────────────────


def ffmpeg_check(path: Path) -> tuple[bool, str]:
    """Decodificación rápida para detectar errores de audio."""
    if not FFMPEG:
        return True, "ffmpeg no disponible (saltado)"
    try:
        result = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(path), "-f", "null", "-"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        stderr = result.stderr.strip()
        if result.returncode != 0:
            return False, f"ffmpeg error: {stderr[:200]}"
        if "Invalid data found" in stderr or "moov atom not found" in stderr:
            return False, f"datos inválidos: {stderr[:200]}"
        return True, "OK (ffmpeg)"
    except subprocess.TimeoutExpired:
        return False, "timeout en decodificación ffmpeg"
    except Exception as e:
        return False, f"error ffmpeg: {e}"


# ─── Reparación ──────────────────────────────────────────────────────────────


def repair_with_mp3val(path: Path) -> tuple[bool, str]:
    """Intenta reparar con mp3val (corrige estructura de frames)."""
    if not MP3VAL:
        return False, "mp3val no disponible"
    try:
        result = subprocess.run(
            ["mp3val", "-f", str(path)], capture_output=True, text=True, timeout=120
        )
        if result.returncode == 0:
            return True, "reparado con mp3val"
        return False, f"mp3val falló: {result.stderr[:100]}"
    except subprocess.TimeoutExpired:
        return False, "timeout mp3val"
    except Exception as e:
        return False, f"error mp3val: {e}"


def repair_with_ffmpeg(path: Path) -> tuple[bool, str]:
    """
    Recodifica el archivo con ffmpeg intentando recuperar el audio.
    Sobrescribe el original si tiene éxito.
    """
    if not FFMPEG:
        return False, "ffmpeg no disponible"
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
            tmp_path = Path(tmp.name)

        result = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "warning",
                "-i",
                str(path),
                "-acodec",
                "libmp3lame",
                "-q:a",
                "2",  # calidad VBR alta
                "-y",  # sobrescribir sin preguntar
                str(tmp_path),
            ],
            capture_output=True,
            text=True,
            timeout=300,
        )

        if result.returncode == 0 and tmp_path.stat().st_size > MIN_VALID_SIZE:
            shutil.move(str(tmp_path), str(path))
            return True, "recodificado con ffmpeg"
        else:
            tmp_path.unlink(missing_ok=True)
            return False, f"recodificación ffmpeg fallida: {result.stderr[:100]}"

    except subprocess.TimeoutExpired:
        return False, "timeout ffmpeg en recodificación"
    except Exception as e:
        return False, f"error ffmpeg repair: {e}"


def try_repair(path: Path) -> tuple[bool, str]:
    """Intenta reparar con mp3val primero, luego con ffmpeg."""
    ok, msg = repair_with_mp3val(path)
    if ok:
        return True, msg
    ok, msg = repair_with_ffmpeg(path)
    return ok, msg


# ─── Procesamiento de un archivo ─────────────────────────────────────────────


def process_file(path: Path, delete: bool, simulate: bool) -> FileResult:
    result = FileResult(path=path, status=Status.OK)
    result.original_size = path.stat().st_size

    # 1. Verificación básica
    ok, detail = basic_check(path)
    if not ok:
        result.status = Status.NO_SYNC
        result.detail = detail
        if result.original_size == 0:
            result.status = Status.EMPTY
        elif result.original_size < MIN_VALID_SIZE:
            result.status = Status.TOO_SMALL
        elif "silencioso" in detail:
            result.status = Status.MOSTLY_SILENT
    else:
        # 2. Verificación mutagen
        ok, detail = mutagen_check(path)
        if not ok:
            result.status = Status.HEADER_ERROR
            result.detail = detail
        else:
            # 3. Verificación ffmpeg (más profunda)
            ok, detail = ffmpeg_check(path)
            if not ok:
                result.status = Status.DECODE_ERROR
                result.detail = detail
            else:
                result.status = Status.OK
                result.detail = detail
                return result

    # El archivo está dañado — intentar reparar
    if not simulate:
        repaired, repair_msg = try_repair(path)
        if repaired:
            result.status = Status.REPAIRED
            result.detail = repair_msg
            result.repaired_size = path.stat().st_size
            return result

    # No se pudo reparar o es simulación
    if delete and not simulate:
        try:
            path.unlink()
            result.status = Status.DELETED
        except Exception as e:
            result.status = Status.UNRECOVERABLE
            result.error = f"no se pudo eliminar: {e}"
    else:
        result.status = Status.UNRECOVERABLE if not simulate else result.status

    return result


# ─── Escaneo de directorio ───────────────────────────────────────────────────


def scan_directory(root: Path) -> list[Path]:
    mp3_files = []
    for dirpath, _, filenames in os.walk(root):
        for fname in filenames:
            if fname.lower().endswith(".mp3"):
                mp3_files.append(Path(dirpath) / fname)
    return sorted(mp3_files)


# ─── Informe de resultados ───────────────────────────────────────────────────

STATUS_LABELS = {
    Status.OK: green("✓ OK"),
    Status.REPAIRED: cyan("⚙ REPARADO"),
    Status.DELETED: red("✗ ELIMINADO"),
    Status.UNRECOVERABLE: red("✗ IRRECUPERABLE"),
    Status.EMPTY: yellow("! VACÍO"),
    Status.TOO_SMALL: yellow("! MUY PEQUEÑO"),
    Status.NO_SYNC: yellow("! SIN SYNC"),
    Status.HEADER_ERROR: yellow("! CABECERA"),
    Status.DECODE_ERROR: yellow("! DECODE"),
    Status.MOSTLY_SILENT: yellow("! SILENCIOSO"),
}


def print_result(r: FileResult, verbose: bool):
    label = STATUS_LABELS.get(r.status, str(r.status))
    name = r.path.name
    if r.status == Status.OK and not verbose:
        return
    detail = f" — {r.detail}" if r.detail else ""
    if r.status == Status.REPAIRED:
        size_info = f" ({r.original_size//1024}KB → {r.repaired_size//1024}KB)"
        print(f"  {label}  {name}{detail}{size_info}")
    elif r.status not in (Status.OK,):
        print(f"  {label}  {name}{detail}")
    else:
        print(f"  {label}  {name}")


def print_summary(s: Summary, simulate: bool):
    print()
    print(bold("══════════════════════════════════════════"))
    print(bold("  RESUMEN" + (" [SIMULACIÓN]" if simulate else "")))
    print(bold("══════════════════════════════════════════"))
    print(f"  Archivos analizados : {s.total}")
    print(f"  {green(f'Correctos           : {s.ok}')}")
    if s.repaired:
        print(f"  {cyan(f'Reparados           : {s.repaired}')}")
    if s.deleted:
        print(f"  {red(f'Eliminados          : {s.deleted}')}")
    if s.unrecoverable:
        print(f"  {red(f'Irrecuperables      : {s.unrecoverable}')}")
    print(bold("══════════════════════════════════════════"))


# ─── Main ────────────────────────────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(
        description="Detecta, repara y/o elimina archivos MP3 corruptos.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ejemplos:
  # Modo simulación (no modifica nada):
  python3 mp3_repair.py /música --simulate

  # Reparar y eliminar irrecuperables:
  python3 mp3_repair.py /música --delete

  # Solo reparar, no eliminar:
  python3 mp3_repair.py /música

  # Mostrar todos los archivos (incluidos OK):
  python3 mp3_repair.py /música --verbose
        """,
    )
    parser.add_argument("directorio", help="Carpeta raíz a escanear")
    parser.add_argument(
        "--delete", action="store_true", help="Eliminar archivos irrecuperables"
    )
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="Modo simulación: solo reportar, no modificar nada",
    )
    parser.add_argument(
        "--verbose", action="store_true", help="Mostrar también archivos en buen estado"
    )
    parser.add_argument(
        "--log", metavar="ARCHIVO", help="Guardar informe en archivo de texto"
    )
    args = parser.parse_args()

    root = Path(args.directorio).resolve()
    if not root.is_dir():
        print(red(f"Error: '{root}' no es un directorio válido."))
        sys.exit(1)

    # Advertencias de dependencias
    if not MUTAGEN_AVAILABLE:
        print(yellow("⚠ mutagen no instalado. Ejecuta: pip install mutagen"))
    if not FFMPEG:
        print(yellow("⚠ ffmpeg no encontrado. Instala con: sudo apt install ffmpeg"))
    if not MP3VAL:
        print(yellow("⚠ mp3val no encontrado. Instala con: sudo apt install mp3val"))

    print()
    print(bold(f"📂 Escaneando: {root}"))
    if args.simulate:
        print(yellow("   [MODO SIMULACIÓN — no se modificará ningún archivo]"))
    print()

    mp3_files = scan_directory(root)
    if not mp3_files:
        print(yellow("No se encontraron archivos MP3."))
        sys.exit(0)

    print(f"  Encontrados {bold(str(len(mp3_files)))} archivos MP3\n")

    summary = Summary(total=len(mp3_files))
    log_lines = [f"Ruta: {root}", f"Total MP3: {len(mp3_files)}", ""]

    iterator = (
        tqdm(mp3_files, unit="archivo", ncols=80) if TQDM_AVAILABLE else mp3_files
    )

    for path in iterator:
        if TQDM_AVAILABLE:
            iterator.set_description(path.name[:40])

        result = process_file(path, delete=args.delete, simulate=args.simulate)
        summary.results.append(result)

        if result.status == Status.OK:
            summary.ok += 1
        elif result.status == Status.REPAIRED:
            summary.repaired += 1
        elif result.status == Status.DELETED:
            summary.deleted += 1
        elif result.status == Status.UNRECOVERABLE:
            summary.unrecoverable += 1
        else:
            summary.unrecoverable += 1  # corruptos no reparados ni eliminados

        log_lines.append(f"[{result.status.name}] {result.path} — {result.detail}")

    # Imprimir resultados
    if TQDM_AVAILABLE:
        print()  # nueva línea tras barra de progreso

    for r in summary.results:
        print_result(r, args.verbose)

    print_summary(summary, args.simulate)

    # Guardar log
    if args.log:
        log_path = Path(args.log)
        log_path.write_text("\n".join(log_lines), encoding="utf-8")
        print(f"\n  Log guardado en: {log_path}")


if __name__ == "__main__":
    main()
