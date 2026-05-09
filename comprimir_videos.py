#!/usr/bin/env python3
"""
Script para comprimir archivos de video sin pérdida perceptible de calidad.
Usa FFmpeg con códec H.265 (HEVC) para máxima compresión.

Requisitos:
    sudo apt install ffmpeg
    pip install tqdm

Uso:
    python3 comprimir_videos.py /ruta/a/tu/carpeta
    python3 comprimir_videos.py /ruta/a/video.mp4
    python3 comprimir_videos.py /ruta/a/carpeta --calidad alta
    python3 comprimir_videos.py /ruta/a/carpeta --calidad media --formato mp4
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

try:
    from tqdm import tqdm
except ImportError:
    print("❌ Error: tqdm no está instalado.")
    print("   Instálalo con: pip install tqdm")
    sys.exit(1)


# Extensiones de video soportadas
EXTENSIONES_VIDEO = {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".mpeg", ".mpg", ".3gp", ".ogv"}

# Niveles de calidad (CRF: menor = mejor calidad, mayor archivo)
# CRF 0 = sin pérdida, CRF 51 = peor calidad
NIVELES_CALIDAD = {
    "maxima": {"descripcion": "Sin pérdida perceptible (CRF 18) - archivos más grandes", "crf": 18, "preset": "slow"},
    "alta": {"descripcion": "Excelente calidad (CRF 22) - buen balance", "crf": 22, "preset": "medium"},
    "media": {"descripcion": "Buena calidad (CRF 26) - mayor compresión", "crf": 26, "preset": "medium"},
    "baja": {"descripcion": "Calidad aceptable (CRF 30) - máxima compresión", "crf": 30, "preset": "fast"},
}


class Spinner:
    """Muestra una animación de spinner mientras se procesa."""

    def __init__(self, mensaje="Procesando"):
        self.mensaje = mensaje
        self.activo = False
        self.hilo = None
        self.frames = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]

    def _animar(self):
        i = 0
        while self.activo:
            frame = self.frames[i % len(self.frames)]
            print(f"\r  {frame} {self.mensaje}...", end="", flush=True)
            time.sleep(0.1)
            i += 1
        print("\r" + " " * (len(self.mensaje) + 15) + "\r", end="", flush=True)

    def iniciar(self, mensaje=None):
        if mensaje:
            self.mensaje = mensaje
        self.activo = True
        self.hilo = threading.Thread(target=self._animar)
        self.hilo.start()

    def detener(self):
        self.activo = False
        if self.hilo:
            self.hilo.join()


def verificar_ffmpeg():
    """Verifica que FFmpeg esté instalado."""
    if shutil.which("ffmpeg") is None:
        print("❌ Error: FFmpeg no está instalado.")
        print("   Instálalo con: sudo apt install ffmpeg")
        sys.exit(1)


def obtener_tamano_legible(bytes_size):
    """Convierte bytes a formato legible (KB, MB, GB)."""
    for unidad in ["B", "KB", "MB", "GB"]:
        if bytes_size < 1024:
            return f"{bytes_size:.2f} {unidad}"
        bytes_size /= 1024
    return f"{bytes_size:.2f} TB"


def obtener_duracion_legible(segundos):
    """Convierte segundos a formato HH:MM:SS."""
    horas = int(segundos // 3600)
    minutos = int((segundos % 3600) // 60)
    segs = int(segundos % 60)
    if horas > 0:
        return f"{horas:02d}:{minutos:02d}:{segs:02d}"
    return f"{minutos:02d}:{segs:02d}"


def obtener_info_video(archivo):
    """Obtiene información del video usando ffprobe."""
    try:
        cmd = ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(archivo)]
        resultado = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if resultado.returncode == 0:
            return json.loads(resultado.stdout)
    except Exception:
        pass
    return None


def comprimir_video(archivo_entrada, archivo_salida, calidad="alta", formato="mp4", callback_progreso=None):
    """
    Comprime un video usando FFmpeg con H.265.

    Args:
        archivo_entrada: Ruta al video original
        archivo_salida: Ruta donde guardar el video comprimido
        calidad: Nivel de calidad (maxima, alta, media, baja)
        formato: Formato de salida (mp4, mkv, webm)
        callback_progreso: Función para reportar progreso

    Returns:
        tuple: (éxito, tamaño_original, tamaño_final, mensaje)
    """
    try:
        tamano_original = os.path.getsize(archivo_entrada)

        # Obtener duración del video
        info = obtener_info_video(archivo_entrada)
        duracion = 0
        if info and "format" in info:
            duracion = float(info["format"].get("duration", 0))

        config = NIVELES_CALIDAD[calidad]

        # Determinar códec según formato
        if formato == "webm":
            video_codec = "libvpx-vp9"
            audio_codec = "libopus"
            extra_params = ["-b:v", "0"]  # VBR para VP9
        else:
            video_codec = "libx265"
            audio_codec = "aac"
            extra_params = ["-tag:v", "hvc1"]  # Compatibilidad con reproductores

        # Construir comando FFmpeg
        cmd = [
            "ffmpeg",
            "-i",
            str(archivo_entrada),
            "-c:v",
            video_codec,
            "-crf",
            str(config["crf"]),
            "-preset",
            config["preset"],
            "-c:a",
            audio_codec,
            "-b:a",
            "128k",
            *extra_params,
            "-movflags",
            "+faststart",  # Optimizar para streaming
            "-y",  # Sobrescribir sin preguntar
            "-progress",
            "pipe:1",  # Reportar progreso
            "-nostats",
            str(archivo_salida),
        ]

        # Ejecutar con captura de progreso
        proceso = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

        # Leer progreso
        tiempo_actual = 0
        for linea in proceso.stdout:
            if linea.startswith("out_time_ms="):
                try:
                    tiempo_ms = int(linea.split("=")[1])
                    tiempo_actual = tiempo_ms / 1_000_000
                    if callback_progreso and duracion > 0:
                        progreso = min(tiempo_actual / duracion * 100, 100)
                        callback_progreso(progreso)
                except ValueError:
                    pass

        proceso.wait()

        if proceso.returncode != 0:
            stderr = proceso.stderr.read()
            return (False, tamano_original, 0, f"Error de FFmpeg: {stderr[:200]}")

        tamano_final = os.path.getsize(archivo_salida)

        # Si el archivo comprimido es más grande, mantener el original
        if tamano_final >= tamano_original:
            os.remove(archivo_salida)
            shutil.copy2(archivo_entrada, archivo_salida)
            tamano_final = tamano_original
            return (True, tamano_original, tamano_final, "Sin mejora (se mantiene original)")

        return (True, tamano_original, tamano_final, "OK")

    except subprocess.TimeoutExpired:
        return (False, 0, 0, "Timeout: el video tardó demasiado")
    except Exception as e:
        return (False, 0, 0, str(e))


def procesar_ruta(ruta, calidad="alta", formato="mp4", sobrescribir=False):
    """
    Procesa videos en una carpeta o un archivo individual.

    Args:
        ruta: Ruta a la carpeta con videos o a un archivo de video
        calidad: Nivel de calidad
        formato: Formato de salida
        sobrescribir: Si True, sobrescribe los originales
    """
    ruta = Path(ruta).resolve()

    if not ruta.exists():
        print(f"❌ Error: '{ruta}' no existe.")
        sys.exit(1)

    # Determinar si es archivo o carpeta
    if ruta.is_file():
        if ruta.suffix.lower() not in EXTENSIONES_VIDEO:
            print(f"❌ Error: '{ruta}' no es un archivo de video soportado.")
            print(f"   Formatos soportados: {', '.join(EXTENSIONES_VIDEO)}")
            sys.exit(1)
        archivos_video = [ruta]
        carpeta = ruta.parent
    else:
        carpeta = ruta
        archivos_video = [f for f in carpeta.iterdir() if f.is_file() and f.suffix.lower() in EXTENSIONES_VIDEO]

    # Crear carpeta de salida
    if sobrescribir:
        carpeta_salida = carpeta
        carpeta_backup = carpeta / "_originales_backup"
        carpeta_backup.mkdir(exist_ok=True)
    else:
        carpeta_salida = carpeta / "_comprimidos"
        carpeta_salida.mkdir(exist_ok=True)

    if not archivos_video:
        print(f"⚠️  No se encontraron archivos de video en '{carpeta}'")
        sys.exit(0)

    # Calcular tamaño total
    tamano_total_original = sum(f.stat().st_size for f in archivos_video)

    print(f"\n{'=' * 65}")
    print("🎬 COMPRESOR DE VIDEOS (H.265/HEVC)")
    print(f"{'=' * 65}")
    print(f"📁 Carpeta: {carpeta}")
    print(f"🎥 Videos encontrados: {len(archivos_video)}")
    print(f"📦 Tamaño total: {obtener_tamano_legible(tamano_total_original)}")
    print(f"🎯 Calidad: {calidad} - {NIVELES_CALIDAD[calidad]['descripcion']}")
    print(f"📼 Formato de salida: {formato}")
    print(f"💾 Salida: {carpeta_salida}")
    print(f"{'=' * 65}\n")

    # Estadísticas globales
    total_original = 0
    total_comprimido = 0
    exitosos = 0
    fallidos = 0

    # Procesar cada video secuencialmente (videos grandes consumen muchos recursos)
    for i, video in enumerate(archivos_video, 1):
        nombre_original = video.name
        nombre_salida = video.stem + f".{formato}"

        if sobrescribir:
            backup_path = carpeta_backup / video.name
            shutil.copy2(video, backup_path)
            salida = carpeta_salida / nombre_salida
        else:
            salida = carpeta_salida / nombre_salida

        # Obtener info del video
        info = obtener_info_video(video)
        duracion_str = ""
        if info and "format" in info:
            duracion = float(info["format"].get("duration", 0))
            duracion_str = f" ({obtener_duracion_legible(duracion)})"

        print(f"[{i}/{len(archivos_video)}] 🎥 {nombre_original}{duracion_str}")
        print(f"    📦 Tamaño: {obtener_tamano_legible(video.stat().st_size)}")

        # Barra de progreso para este video
        with tqdm(
            total=100,
            desc="    ⏳ Comprimiendo",
            unit="%",
            bar_format="    {desc}: {bar:30} {percentage:3.0f}%",
            colour="cyan",
            leave=True,
        ) as pbar:
            ultimo_progreso = [0]

            def actualizar_progreso(progreso):
                incremento = progreso - ultimo_progreso[0]
                if incremento > 0:
                    pbar.update(incremento)
                    ultimo_progreso[0] = progreso

            exito, tam_orig, tam_final, mensaje = comprimir_video(video, salida, calidad, formato, actualizar_progreso)

            # Completar la barra si no llegó al 100%
            if ultimo_progreso[0] < 100:
                pbar.update(100 - ultimo_progreso[0])

        if exito:
            exitosos += 1
            total_original += tam_orig
            total_comprimido += tam_final

            if tam_orig > 0 and tam_orig != tam_final:
                reduccion = ((tam_orig - tam_final) / tam_orig) * 100
                print(
                    f"    ✅ {obtener_tamano_legible(tam_orig)} → {obtener_tamano_legible(tam_final)} (-{reduccion:.1f}%)"
                )
            else:
                print(f"    ⚠️  {mensaje}")
        else:
            fallidos += 1
            print(f"    ❌ Error: {mensaje}")

        print()

    # Resumen final
    print(f"{'=' * 65}")
    print("📊 RESUMEN")
    print(f"{'=' * 65}")
    print(f"  ✅ Exitosos: {exitosos}")
    print(f"  ❌ Fallidos: {fallidos}")

    if total_original > 0:
        reduccion_total = ((total_original - total_comprimido) / total_original) * 100
        ahorro = total_original - total_comprimido
        print(f"\n  📦 Tamaño original total:   {obtener_tamano_legible(total_original)}")
        print(f"  📦 Tamaño comprimido total: {obtener_tamano_legible(total_comprimido)}")
        print(f"  💾 Espacio ahorrado:        {obtener_tamano_legible(ahorro)} (-{reduccion_total:.1f}%)")

    if not sobrescribir:
        print(f"\n  📁 Videos comprimidos en: {carpeta_salida}")
    else:
        print(f"\n  📁 Originales respaldados en: {carpeta_backup}")

    print(f"{'=' * 65}\n")


def main():
    parser = argparse.ArgumentParser(
        description="Comprime archivos de video sin pérdida perceptible de calidad usando H.265.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Niveles de calidad disponibles:
  maxima - Sin pérdida perceptible (CRF 18), archivos más grandes
  alta   - Excelente calidad (CRF 22), buen balance [DEFAULT]
  media  - Buena calidad (CRF 26), mayor compresión
  baja   - Calidad aceptable (CRF 30), máxima compresión

Formatos de salida:
  mp4  - Máxima compatibilidad [DEFAULT]
  mkv  - Mejor para múltiples pistas de audio/subtítulos
  webm - Ideal para web (usa VP9)

Ejemplos:
  %(prog)s /home/usuario/video.mp4
  %(prog)s /home/usuario/videos/
  %(prog)s /home/usuario/videos --calidad maxima
  %(prog)s /home/usuario/videos --calidad media --formato mkv
  %(prog)s /home/usuario/videos --sobrescribir
        """,
    )

    parser.add_argument("ruta", help="Ruta a un archivo de video o carpeta con videos")

    parser.add_argument(
        "--calidad", "-c", choices=list(NIVELES_CALIDAD.keys()), default="alta", help="Nivel de calidad (default: alta)"
    )

    parser.add_argument(
        "--formato", "-f", choices=["mp4", "mkv", "webm"], default="mp4", help="Formato de salida (default: mp4)"
    )

    parser.add_argument(
        "--sobrescribir", "-s", action="store_true", help="Sobrescribir archivos originales (se hace backup automático)"
    )

    args = parser.parse_args()

    # Verificar requisitos
    verificar_ffmpeg()

    # Procesar
    procesar_ruta(args.ruta, calidad=args.calidad, formato=args.formato, sobrescribir=args.sobrescribir)


if __name__ == "__main__":
    main()
