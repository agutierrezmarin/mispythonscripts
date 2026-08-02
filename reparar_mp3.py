#!/usr/bin/env python3
"""
reparar_mp3.py
==============
Recorre un directorio y subdirectorios buscando archivos .mp3, detecta si
están dañados (típicamente: mismo tamaño de archivo pero la reproducción
se corta a la mitad) e intenta repararlos.

Estrategia de reparación (en orden):
    1. mp3val -f      -> repara headers de frame / índice VBR sin recodificar
    2. ffmpeg -c copy -> remux forzado (salta frames corruptos)
    3. ffmpeg reencode -> última opción, recodifica a MP3 nuevo (192k por defecto)

Si ninguna reparación funciona, el archivo se elimina (o se mueve a una
carpeta de cuarentena si se usa --cuarentena en vez de borrado directo).

Requisitos del sistema (Debian/Ubuntu):
    sudo apt install mp3val ffmpeg

Requisitos de Python (dentro de tu venv myvenv_scripts):
    pip install mutagen colorama tqdm

Uso típico:
    # Simulación (no modifica nada, solo reporta qué haría)
    python3 reparar_mp3.py /ruta/musica --simular

    # Ejecución real, con respaldo de originales antes de tocar nada
    python3 reparar_mp3.py /ruta/musica --respaldo /ruta/respaldos

    # Ejecución real, mandando a cuarentena en vez de borrar los irreparables
    python3 reparar_mp3.py /ruta/musica --cuarentena /ruta/cuarentena

    # Ver ayuda completa
    python3 reparar_mp3.py --help
"""

import argparse
import logging
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# Dependencias opcionales con degradación elegante
# ---------------------------------------------------------------------------
try:
    from colorama import Fore, Style, init as colorama_init

    colorama_init(autoreset=True)
    COLOR_OK = Fore.GREEN
    COLOR_WARN = Fore.YELLOW
    COLOR_ERR = Fore.RED
    COLOR_INFO = Fore.CYAN
    COLOR_RESET = Style.RESET_ALL
except ImportError:
    COLOR_OK = COLOR_WARN = COLOR_ERR = COLOR_INFO = COLOR_RESET = ""

try:
    from tqdm import tqdm

    HAS_TQDM = True
except ImportError:
    HAS_TQDM = False

try:
    from mutagen.mp3 import MP3

    HAS_MUTAGEN = True
except ImportError:
    HAS_MUTAGEN = False


# ---------------------------------------------------------------------------
# Configuración de logging
# ---------------------------------------------------------------------------
def configurar_logging(verbose: bool, archivo_log: Path):
    nivel = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=nivel,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=[
            logging.FileHandler(archivo_log, encoding="utf-8"),
            logging.StreamHandler(sys.stdout) if verbose else logging.NullHandler(),
        ],
    )


# ---------------------------------------------------------------------------
# Verificación de dependencias del sistema
# ---------------------------------------------------------------------------
def verificar_herramientas():
    faltantes = []
    tiene_mp3val = shutil.which("mp3val") is not None
    tiene_ffmpeg = shutil.which("ffmpeg") is not None
    tiene_ffprobe = shutil.which("ffprobe") is not None

    if not tiene_ffmpeg or not tiene_ffprobe:
        faltantes.append("ffmpeg (incluye ffprobe)")
    if not tiene_mp3val:
        print(
            f"{COLOR_WARN}[AVISO] mp3val no está instalado. Se usará solo ffmpeg "
            f"como método de reparación (menos preciso).{COLOR_RESET}"
        )
        print(
            f"{COLOR_WARN}         Instálalo con: sudo apt install mp3val{COLOR_RESET}"
        )

    if faltantes:
        print(
            f"{COLOR_ERR}[ERROR] Faltan herramientas obligatorias: {', '.join(faltantes)}{COLOR_RESET}"
        )
        print(f"{COLOR_ERR}        Instala con: sudo apt install ffmpeg{COLOR_RESET}")
        sys.exit(1)

    return tiene_mp3val


# ---------------------------------------------------------------------------
# Detección de corrupción
# ---------------------------------------------------------------------------
def obtener_duracion_metadata(filepath: Path) -> float | None:
    """Duración reportada por el header/índice del archivo (ffprobe)."""
    try:
        resultado = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(filepath),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        valor = resultado.stdout.strip()
        return float(valor) if valor else None
    except (subprocess.TimeoutExpired, ValueError, Exception):
        return None


def obtener_duracion_decodificada(filepath: Path) -> tuple[float | None, bool]:
    """
    Decodifica el archivo completo (sin generar salida) y mide cuánto audio
    realmente se pudo decodificar antes de un error o el fin del stream.
    Devuelve (segundos_decodificados, hubo_error_en_stderr).
    """
    try:
        resultado = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(filepath), "-f", "null", "-"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        stderr = resultado.stderr
        hubo_error = bool(stderr.strip())

        # ffmpeg con -v error no imprime tiempo si todo va bien; usamos
        # ffprobe con "packet=pts_time" del último paquete como duración real.
        resultado2 = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "packet=pts_time",
                "-of",
                "csv=p=0",
                str(filepath),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        lineas = [l for l in resultado2.stdout.strip().splitlines() if l.strip()]
        ultimo_pts = None
        for linea in reversed(lineas):
            try:
                ultimo_pts = float(linea)
                break
            except ValueError:
                continue

        return ultimo_pts, hubo_error
    except subprocess.TimeoutExpired:
        return None, True
    except Exception:
        return None, True


def esta_danado(
    filepath: Path, margen_tolerancia: float = 2.0
) -> tuple[bool, str, float | None, float | None]:
    """
    Determina si el archivo está dañado comparando la duración declarada
    en metadata contra la duración real decodificable.

    Devuelve (esta_danado, motivo, duracion_meta, duracion_real).
    Las duraciones se devuelven SIEMPRE que se pudieron calcular, para que
    quien llame pueda usar duracion_meta como referencia de la duración
    "original esperada" antes de intentar reparar.
    """
    duracion_meta = obtener_duracion_metadata(filepath)
    if duracion_meta is None:
        return (
            True,
            "No se pudo leer metadata/duración (archivo posiblemente corrupto)",
            None,
            None,
        )

    duracion_real, hubo_error = obtener_duracion_decodificada(filepath)

    if duracion_real is None:
        return (
            True,
            "No se pudo decodificar ningún paquete de audio",
            duracion_meta,
            None,
        )

    diferencia = duracion_meta - duracion_real
    if diferencia > margen_tolerancia:
        return (
            True,
            (
                f"Corte detectado: metadata indica {duracion_meta:.1f}s "
                f"pero solo se decodifican {duracion_real:.1f}s "
                f"(faltan {diferencia:.1f}s)"
            ),
            duracion_meta,
            duracion_real,
        )

    if hubo_error:
        return (
            True,
            "ffmpeg reportó errores de decodificación en el stream",
            duracion_meta,
            duracion_real,
        )

    return False, "OK", duracion_meta, duracion_real


def verificar_reparacion(
    filepath: Path,
    duracion_esperada: float | None,
    margen_tolerancia: float,
    ratio_minimo: float,
) -> tuple[bool, str]:
    """
    Verifica que un archivo recién reparado tenga una duración aceptable
    COMPARADA CONTRA LA DURACIÓN ORIGINAL (capturada antes de reparar).

    Esto evita el problema de que, tras remuxear/recodificar, el propio
    contenedor recalcule su metadata para que "cuadre" con el audio corto
    que quedó, haciendo parecer que el archivo está íntegro cuando en
    realidad perdió la mayor parte de la canción.
    """
    duracion_real, hubo_error = obtener_duracion_decodificada(filepath)

    if duracion_real is None or duracion_real <= 0:
        return False, "El archivo reparado no se puede decodificar"

    if duracion_esperada is None or duracion_esperada <= 0:
        # No teníamos una referencia confiable de la duración original.
        if hubo_error:
            return False, "No hay referencia original y ffmpeg aún reporta errores"
        return (
            True,
            f"OK (sin referencia de duración original, decodifica {duracion_real:.1f}s)",
        )

    ratio = duracion_real / duracion_esperada
    diferencia = duracion_esperada - duracion_real

    if diferencia <= margen_tolerancia or ratio >= ratio_minimo:
        return True, (
            f"Duración aceptable: {duracion_real:.1f}s de "
            f"{duracion_esperada:.1f}s originales ({ratio * 100:.0f}%)"
        )

    return False, (
        f"Reparación insuficiente: quedó en {duracion_real:.1f}s de "
        f"{duracion_esperada:.1f}s originales ({ratio * 100:.0f}%) — se descarta"
    )


# ---------------------------------------------------------------------------
# Métodos de reparación
# ---------------------------------------------------------------------------
def intentar_mp3val(
    filepath: Path,
    duracion_original: float | None,
    tolerancia: float,
    ratio_minimo: float,
) -> tuple[bool, str]:
    """
    mp3val -f repara in-place. Si el resultado no alcanza el ratio mínimo
    de duración respecto al original, se restaura el archivo desde el
    backup que mp3val genera y se reporta como fallido (no se conserva
    un archivo truncado).
    """
    bak = filepath.with_suffix(filepath.suffix + ".bak")
    try:
        resultado = subprocess.run(
            ["mp3val", "-f", str(filepath)], capture_output=True, text=True, timeout=60
        )
    except Exception as e:
        if bak.exists():
            bak.unlink()
        return False, f"mp3val lanzó una excepción: {e}"

    if resultado.returncode != 0:
        if bak.exists():
            bak.unlink()
        return False, "mp3val no pudo procesar el archivo"

    if not bak.exists():
        return False, "mp3val no encontró/realizó cambios"

    ok, motivo = verificar_reparacion(
        filepath, duracion_original, tolerancia, ratio_minimo
    )
    if ok:
        bak.unlink()
        return True, motivo
    else:
        # Descartamos el intento: restauramos el original tal como estaba.
        bak.replace(filepath)
        return False, motivo


def intentar_ffmpeg_remux(
    filepath: Path,
    duracion_original: float | None,
    tolerancia: float,
    ratio_minimo: float,
) -> tuple[bool, str]:
    """Remux (copia de stream) saltando frames corruptos. No toca el original
    hasta confirmar que el resultado tiene una duración aceptable."""
    temp = filepath.with_name(filepath.stem + "_temp_remux.mp3")
    try:
        resultado = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-err_detect",
                "ignore_err",
                "-i",
                str(filepath),
                "-c",
                "copy",
                str(temp),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
    except Exception as e:
        if temp.exists():
            temp.unlink()
        return False, f"ffmpeg remux lanzó una excepción: {e}"

    if resultado.returncode != 0 or not temp.exists() or temp.stat().st_size == 0:
        if temp.exists():
            temp.unlink()
        return False, "ffmpeg remux no generó un archivo válido"

    ok, motivo = verificar_reparacion(temp, duracion_original, tolerancia, ratio_minimo)
    if ok:
        shutil.move(str(temp), str(filepath))
        return True, motivo
    else:
        temp.unlink()
        return False, motivo


def intentar_ffmpeg_reencode(
    filepath: Path,
    duracion_original: float | None,
    tolerancia: float,
    ratio_minimo: float,
    bitrate: str = "192k",
) -> tuple[bool, str]:
    """Última opción: recodifica desde cero. Igual que en remux, no
    sobrescribe el original si el resultado quedó demasiado corto."""
    temp = filepath.with_name(filepath.stem + "_temp_reenc.mp3")
    try:
        resultado = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-err_detect",
                "ignore_err",
                "-i",
                str(filepath),
                "-vn",
                "-acodec",
                "libmp3lame",
                "-b:a",
                bitrate,
                str(temp),
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
    except Exception as e:
        if temp.exists():
            temp.unlink()
        return False, f"ffmpeg reencode lanzó una excepción: {e}"

    if resultado.returncode != 0 or not temp.exists() or temp.stat().st_size == 0:
        if temp.exists():
            temp.unlink()
        return False, "ffmpeg reencode no generó un archivo válido"

    ok, motivo = verificar_reparacion(temp, duracion_original, tolerancia, ratio_minimo)
    if ok:
        shutil.move(str(temp), str(filepath))
        return True, motivo
    else:
        temp.unlink()
        return False, motivo


# ---------------------------------------------------------------------------
# Procesamiento de un archivo
# ---------------------------------------------------------------------------
class ResultadoArchivo:
    def __init__(self, ruta: Path):
        self.ruta = ruta
        self.estado_inicial = ""
        self.accion = ""
        self.metodo_reparacion = ""
        self.resultado_final = ""


def procesar_archivo(filepath: Path, args, tiene_mp3val: bool) -> ResultadoArchivo:
    res = ResultadoArchivo(filepath)
    logging.debug(f"Analizando: {filepath}")

    danado, motivo, duracion_original, _ = esta_danado(
        filepath, margen_tolerancia=args.tolerancia
    )
    res.estado_inicial = motivo

    if not danado:
        res.accion = "SIN_CAMBIOS"
        res.resultado_final = "Archivo íntegro, no requiere reparación"
        return res

    print(f"{COLOR_WARN}[DAÑADO]{COLOR_RESET} {filepath.name} -> {motivo}")

    if args.simular:
        res.accion = "SIMULACION"
        res.resultado_final = (
            "Se intentaría reparar (modo simulación, sin cambios reales)"
        )
        return res

    # Respaldo del original antes de tocar nada
    if args.respaldo:
        destino_respaldo = Path(args.respaldo) / filepath.relative_to(args.directorio)
        destino_respaldo.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(filepath, destino_respaldo)
        logging.debug(f"Respaldo creado en {destino_respaldo}")

    # duracion_original es la referencia FIJA contra la que se valida
    # cualquier intento de reparación (ninguno de los métodos la vuelve
    # a recalcular, así que un archivo que quedó truncado nunca pasa).
    ultimo_motivo_fallo = motivo

    intentos = []
    if tiene_mp3val:
        intentos.append(
            (
                "mp3val",
                lambda: intentar_mp3val(
                    filepath, duracion_original, args.tolerancia, args.ratio_minimo
                ),
            )
        )
    intentos.append(
        (
            "ffmpeg-remux",
            lambda: intentar_ffmpeg_remux(
                filepath, duracion_original, args.tolerancia, args.ratio_minimo
            ),
        )
    )
    intentos.append(
        (
            "ffmpeg-reencode",
            lambda: intentar_ffmpeg_reencode(
                filepath,
                duracion_original,
                args.tolerancia,
                args.ratio_minimo,
                bitrate=args.bitrate,
            ),
        )
    )

    for nombre_metodo, funcion in intentos:
        exito, motivo_intento = funcion()
        logging.debug(
            f"{filepath.name}: intento {nombre_metodo} -> {exito} ({motivo_intento})"
        )
        if exito:
            res.accion = "REPARADO"
            res.metodo_reparacion = nombre_metodo
            res.resultado_final = motivo_intento
            print(
                f"{COLOR_OK}[REPARADO]{COLOR_RESET} {filepath.name} ({nombre_metodo}) — {motivo_intento}"
            )
            return res
        ultimo_motivo_fallo = motivo_intento

    # Ningún método logró una duración aceptable -> se descarta el archivo,
    # nunca se conserva una versión truncada.
    if args.cuarentena:
        destino = Path(args.cuarentena) / filepath.relative_to(args.directorio)
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(filepath), str(destino))
        res.accion = "CUARENTENA"
        res.resultado_final = f"{ultimo_motivo_fallo} — movido a {destino}"
        print(
            f"{COLOR_ERR}[CUARENTENA]{COLOR_RESET} {filepath.name} — {ultimo_motivo_fallo}"
        )
    else:
        filepath.unlink()
        res.accion = "ELIMINADO"
        res.resultado_final = f"{ultimo_motivo_fallo} — archivo eliminado"
        print(
            f"{COLOR_ERR}[ELIMINADO]{COLOR_RESET} {filepath.name} — {ultimo_motivo_fallo}"
        )

    return res


# ---------------------------------------------------------------------------
# Reporte
# ---------------------------------------------------------------------------
def generar_reporte(resultados: list[ResultadoArchivo], ruta_reporte: Path, args):
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conteos = {}
    for r in resultados:
        conteos[r.accion] = conteos.get(r.accion, 0) + 1

    with open(ruta_reporte, "w", encoding="utf-8") as f:
        f.write("=" * 70 + "\n")
        f.write("REPORTE DE REPARACIÓN DE ARCHIVOS MP3\n")
        f.write("=" * 70 + "\n")
        f.write(f"Fecha:              {ahora}\n")
        f.write(f"Directorio escaneado: {args.directorio}\n")
        f.write(
            f"Modo:               {'SIMULACIÓN' if args.simular else 'EJECUCIÓN REAL'}\n"
        )
        f.write(f"Total analizados:   {len(resultados)}\n")
        f.write("-" * 70 + "\n")
        for accion, cantidad in sorted(conteos.items()):
            f.write(f"  {accion:15s}: {cantidad}\n")
        f.write("-" * 70 + "\n\n")

        f.write("DETALLE POR ARCHIVO\n")
        f.write("=" * 70 + "\n\n")
        for r in resultados:
            if r.accion == "SIN_CAMBIOS":
                continue  # no saturamos el reporte con los que ya estaban bien
            f.write(f"Archivo:   {r.ruta}\n")
            f.write(f"Estado inicial: {r.estado_inicial}\n")
            f.write(f"Acción:    {r.accion}\n")
            if r.metodo_reparacion:
                f.write(f"Método:    {r.metodo_reparacion}\n")
            f.write(f"Resultado: {r.resultado_final}\n")
            f.write("-" * 70 + "\n")

        f.write(f"\nArchivos íntegros (sin cambios): {conteos.get('SIN_CAMBIOS', 0)}\n")

    print(f"\n{COLOR_INFO}Reporte generado en: {ruta_reporte}{COLOR_RESET}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Detecta y repara archivos MP3 dañados (reproducción cortada) "
        "recorriendo un directorio recursivamente.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "directorio", type=str, help="Directorio raíz a escanear (recursivo)"
    )
    parser.add_argument(
        "--simular",
        action="store_true",
        help="No modifica nada, solo reporta qué haría",
    )
    parser.add_argument(
        "--respaldo",
        type=str,
        default=None,
        help="Carpeta donde guardar copia de los originales antes de reparar",
    )
    parser.add_argument(
        "--cuarentena",
        type=str,
        default=None,
        help="En vez de eliminar los irreparables, moverlos a esta carpeta",
    )
    parser.add_argument(
        "--bitrate",
        type=str,
        default="192k",
        help="Bitrate para recodificación de último recurso (default: 192k)",
    )
    parser.add_argument(
        "--tolerancia",
        type=float,
        default=2.0,
        help="Segundos de diferencia tolerados entre duración de "
        "metadata y duración real decodificada (default: 2.0)",
    )
    parser.add_argument(
        "--ratio-minimo",
        type=float,
        default=0.95,
        dest="ratio_minimo",
        help="Fracción mínima (0-1) de la duración ORIGINAL que debe "
        "conservar un archivo reparado. Si un intento de reparación "
        "queda por debajo de este ratio se descarta y se prueba el "
        "siguiente método; si ninguno lo alcanza, el archivo se "
        "elimina/cuarentena en vez de guardarlo truncado "
        "(default: 0.95, es decir 95%%)",
    )
    parser.add_argument(
        "--verbose", action="store_true", help="Salida detallada en consola"
    )
    parser.add_argument(
        "--reporte",
        type=str,
        default=None,
        help="Ruta del archivo de reporte .txt (default: junto al script)",
    )
    args = parser.parse_args()

    directorio = Path(args.directorio).expanduser().resolve()
    args.directorio = directorio
    if not directorio.is_dir():
        print(f"{COLOR_ERR}[ERROR] El directorio no existe: {directorio}{COLOR_RESET}")
        sys.exit(1)

    marca_tiempo = datetime.now().strftime("%Y%m%d_%H%M%S")
    ruta_log = (
        Path(args.reporte).parent / f"reparar_mp3_{marca_tiempo}.log"
        if args.reporte
        else Path.cwd() / f"reparar_mp3_{marca_tiempo}.log"
    )
    ruta_reporte = (
        Path(args.reporte)
        if args.reporte
        else Path.cwd() / f"reporte_mp3_{marca_tiempo}.txt"
    )

    configurar_logging(args.verbose, ruta_log)

    tiene_mp3val = verificar_herramientas()

    if args.simular:
        print(
            f"{COLOR_INFO}=== MODO SIMULACIÓN: no se modificará ningún archivo ==={COLOR_RESET}\n"
        )

    archivos_mp3 = list(directorio.rglob("*.mp3")) + list(directorio.rglob("*.MP3"))
    archivos_mp3 = sorted(set(archivos_mp3))

    if not archivos_mp3:
        print(
            f"{COLOR_WARN}No se encontraron archivos .mp3 en {directorio}{COLOR_RESET}"
        )
        sys.exit(0)

    print(
        f"{COLOR_INFO}Se encontraron {len(archivos_mp3)} archivos .mp3. Analizando...{COLOR_RESET}\n"
    )

    resultados = []
    iterador = (
        tqdm(archivos_mp3, unit="archivo")
        if HAS_TQDM and not args.verbose
        else archivos_mp3
    )

    for filepath in iterador:
        try:
            resultado = procesar_archivo(filepath, args, tiene_mp3val)
            resultados.append(resultado)
        except Exception as e:
            logging.error(f"Error inesperado procesando {filepath}: {e}")
            r = ResultadoArchivo(filepath)
            r.accion = "ERROR"
            r.resultado_final = f"Excepción no controlada: {e}"
            resultados.append(r)

    generar_reporte(resultados, ruta_reporte, args)

    reparados = sum(1 for r in resultados if r.accion == "REPARADO")
    eliminados = sum(1 for r in resultados if r.accion == "ELIMINADO")
    cuarentena = sum(1 for r in resultados if r.accion == "CUARENTENA")
    print(
        f"\n{COLOR_OK}Reparados: {reparados}{COLOR_RESET}  "
        f"{COLOR_ERR}Eliminados: {eliminados}{COLOR_RESET}  "
        f"{COLOR_WARN}Cuarentena: {cuarentena}{COLOR_RESET}"
    )


if __name__ == "__main__":
    main()
