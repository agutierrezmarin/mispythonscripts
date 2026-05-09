#!/usr/bin/env python3
"""
Script para comprimir archivos PDF en una carpeta específica.
Usa Ghostscript para obtener la mejor compresión posible.

Requisitos:
    sudo apt install ghostscript
    pip install tqdm

Uso:
    python3 comprimir_pdfs.py /ruta/a/tu/carpeta
    python3 comprimir_pdfs.py /ruta/a/tu/carpeta --nivel extremo # compresión extrema
    python3 comprimir_pdfs.py /ruta/a/tu/carpeta --nivel screen  # máxima compresión
    python3 comprimir_pdfs.py /ruta/a/tu/carpeta --nivel ebook   # buena compresión (default)
    python3 comprimir_pdfs.py /ruta/a/tu/carpeta --nivel printer # calidad para impresión
"""

import argparse
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

try:
    from tqdm import tqdm
except ImportError:
    print("❌ Error: tqdm no está instalado.")
    print("   Instálalo con: pip install tqdm")
    sys.exit(1)


# Niveles de compresión de Ghostscript (de mayor a menor compresión)
NIVELES_COMPRESION = {
    "extremo": {
        "descripcion": "Compresión extrema (40 dpi) - tamaño mínimo absoluto",
        "settings": "/screen",
        "dpi": 40,
    },
    "screen": {"descripcion": "Máxima compresión (72 dpi) - ideal para pantalla", "settings": "/screen", "dpi": 72},
    "ebook": {"descripcion": "Buena compresión (150 dpi) - ideal para eBooks", "settings": "/ebook", "dpi": 150},
    "printer": {"descripcion": "Calidad media (300 dpi) - para impresión", "settings": "/printer", "dpi": 300},
    "prepress": {
        "descripcion": "Alta calidad (300 dpi) - preimpresión profesional",
        "settings": "/prepress",
        "dpi": 300,
    },
}


def verificar_ghostscript():
    """Verifica que Ghostscript esté instalado."""
    if shutil.which("gs") is None:
        print("❌ Error: Ghostscript no está instalado.")
        print("   Instálalo con: sudo apt install ghostscript")
        sys.exit(1)


class Spinner:
    """Muestra una animación de spinner mientras se procesa un archivo."""

    def __init__(self, mensaje="Procesando"):
        self.mensaje = mensaje
        self.activo = False
        self.hilo = None
        self.frames = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
        # Animación alternativa con emojis
        # self.frames = ["🕐", "🕑", "🕒", "🕓", "🕔", "🕕", "🕖", "🕗", "🕘", "🕙", "🕚", "🕛"]

    def _animar(self):
        i = 0
        while self.activo:
            frame = self.frames[i % len(self.frames)]
            print(f"\r  {frame} {self.mensaje}...", end="", flush=True)
            time.sleep(0.1)
            i += 1
        print("\r" + " " * (len(self.mensaje) + 10) + "\r", end="", flush=True)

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


def obtener_tamano_legible(bytes_size):
    """Convierte bytes a formato legible (KB, MB, GB)."""
    for unidad in ["B", "KB", "MB", "GB"]:
        if bytes_size < 1024:
            return f"{bytes_size:.2f} {unidad}"
        bytes_size /= 1024
    return f"{bytes_size:.2f} TB"


def comprimir_pdf(archivo_entrada, archivo_salida, nivel="ebook", mostrar_spinner=False):
    """
    Comprime un PDF usando Ghostscript.

    Args:
        archivo_entrada: Ruta al PDF original
        archivo_salida: Ruta donde guardar el PDF comprimido
        nivel: Nivel de compresión (extremo, screen, ebook, printer, prepress)
        mostrar_spinner: Si True, muestra animación durante la compresión

    Returns:
        tuple: (éxito, tamaño_original, tamaño_final, mensaje)
    """
    try:
        tamano_original = os.path.getsize(archivo_entrada)

        config = NIVELES_COMPRESION[nivel]
        dpi = config.get("dpi", 72)

        # Comando Ghostscript con optimizaciones según nivel
        cmd = [
            "gs",
            "-sDEVICE=pdfwrite",
            "-dCompatibilityLevel=1.4",
            f"-dPDFSETTINGS={config['settings']}",
            "-dNOPAUSE",
            "-dQUIET",
            "-dBATCH",
            # Optimizaciones de imágenes
            "-dDetectDuplicateImages=true",
            "-dColorImageDownsampleType=/Bicubic",
            f"-dColorImageResolution={dpi}",
            "-dGrayImageDownsampleType=/Bicubic",
            f"-dGrayImageResolution={dpi}",
            "-dMonoImageDownsampleType=/Subsample",
            f"-dMonoImageResolution={dpi}",
            # Optimizaciones de fuentes
            "-dCompressFonts=true",
            "-dSubsetFonts=true",
            "-dEmbedAllFonts=true",
            # Optimizaciones generales
            "-dOptimize=true",
            "-dPrinted=false",
            "-dFastWebView=false",
        ]

        # Configuraciones adicionales para compresión extrema
        if nivel == "extremo":
            cmd.extend(
                [
                    # Forzar recompresión agresiva
                    "-dDownsampleColorImages=true",
                    "-dDownsampleGrayImages=true",
                    "-dDownsampleMonoImages=true",
                    "-dColorImageDownsampleThreshold=1.0",
                    "-dGrayImageDownsampleThreshold=1.0",
                    "-dMonoImageDownsampleThreshold=1.0",
                    # Compresión JPEG agresiva
                    "-dAutoFilterColorImages=false",
                    "-dAutoFilterGrayImages=false",
                    "-dColorImageFilter=/DCTEncode",
                    "-dGrayImageFilter=/DCTEncode",
                    "-dJPEGQ=40",
                    # Eliminar metadata innecesaria
                    "-dFastWebView=false",
                    "-dDoThumbnails=false",
                    "-dCreateJobTicket=false",
                    "-dPreserveEPSInfo=false",
                    "-dPreserveOPIComments=false",
                    "-dPreserveOverprintSettings=false",
                    "-dUCRandBGInfo=/Remove",
                    "-dCannotEmbedFontPolicy=/Warning",
                ]
            )

        cmd.extend([f"-sOutputFile={archivo_salida}", str(archivo_entrada)])

        resultado = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=300,  # 5 minutos máximo por archivo
        )

        if resultado.returncode != 0:
            return (False, tamano_original, 0, f"Error de Ghostscript: {resultado.stderr}")

        tamano_final = os.path.getsize(archivo_salida)

        # Si el archivo comprimido es más grande, mantener el original
        if tamano_final >= tamano_original:
            os.remove(archivo_salida)
            shutil.copy2(archivo_entrada, archivo_salida)
            tamano_final = tamano_original
            return (True, tamano_original, tamano_final, "Sin mejora (se mantiene original)")

        return (True, tamano_original, tamano_final, "OK")

    except subprocess.TimeoutExpired:
        return (False, 0, 0, "Timeout: el archivo tardó demasiado")
    except Exception as e:
        return (False, 0, 0, str(e))


def procesar_carpeta(ruta, nivel="ebook", sobrescribir=False, paralelo=4):
    """
    Procesa PDFs en una carpeta o un archivo individual.

    Args:
        ruta: Ruta a la carpeta con PDFs o a un archivo PDF individual
        nivel: Nivel de compresión
        sobrescribir: Si True, sobrescribe los originales
        paralelo: Número de procesos paralelos
    """
    ruta = Path(ruta).resolve()

    if not ruta.exists():
        print(f"❌ Error: '{ruta}' no existe.")
        sys.exit(1)

    # Determinar si es archivo o carpeta
    if ruta.is_file():
        if ruta.suffix.lower() != ".pdf":
            print(f"❌ Error: '{ruta}' no es un archivo PDF.")
            sys.exit(1)
        archivos_pdf = [ruta]
        carpeta = ruta.parent
    else:
        carpeta = ruta
        archivos_pdf = list(carpeta.glob("*.pdf")) + list(carpeta.glob("*.PDF"))

    # Crear carpeta de salida
    if sobrescribir:
        carpeta_salida = carpeta
        carpeta_backup = carpeta / "_originales_backup"
        carpeta_backup.mkdir(exist_ok=True)
    else:
        carpeta_salida = carpeta / "_comprimidos"
        carpeta_salida.mkdir(exist_ok=True)

    if not archivos_pdf:
        print(f"⚠️  No se encontraron archivos PDF en '{carpeta}'")
        sys.exit(0)

    print(f"\n{'=' * 60}")
    print("🔧 COMPRESOR DE PDFs")
    print(f"{'=' * 60}")
    print(f"📁 Carpeta: {carpeta}")
    print(f"📄 Archivos encontrados: {len(archivos_pdf)}")
    print(f"🎯 Nivel de compresión: {nivel} - {NIVELES_COMPRESION[nivel]['descripcion']}")
    print(f"💾 Salida: {carpeta_salida}")
    print(f"{'=' * 60}\n")

    # Estadísticas globales
    total_original = 0
    total_comprimido = 0
    exitosos = 0
    fallidos = 0

    # Preparar tareas
    tareas = []
    for pdf in archivos_pdf:
        if sobrescribir:
            # Hacer backup primero
            backup_path = carpeta_backup / pdf.name
            shutil.copy2(pdf, backup_path)
            salida = pdf
        else:
            salida = carpeta_salida / pdf.name
        tareas.append((pdf, salida))

    # Procesar con barra de progreso
    print("Procesando archivos...\n")

    resultados = []
    spinner = Spinner()

    # Barra de progreso principal
    with tqdm(
        total=len(tareas),
        desc="📄 Comprimiendo PDFs",
        unit="archivo",
        bar_format="{l_bar}{bar:30}{r_bar}{bar:-10b}",
        colour="green",
    ) as pbar:
        with ThreadPoolExecutor(max_workers=paralelo) as executor:
            futuros = {
                executor.submit(comprimir_pdf, entrada, salida, nivel): (entrada, salida) for entrada, salida in tareas
            }

            for futuro in as_completed(futuros):
                entrada, salida = futuros[futuro]
                exito, tam_orig, tam_final, mensaje = futuro.result()

                if exito:
                    exitosos += 1
                    total_original += tam_orig
                    total_comprimido += tam_final

                    if tam_orig > 0 and tam_orig != tam_final:
                        reduccion = ((tam_orig - tam_final) / tam_orig) * 100
                        pbar.write(f"  ✅ {entrada.name}")
                        pbar.write(
                            f"     {obtener_tamano_legible(tam_orig)} → {obtener_tamano_legible(tam_final)} ({'-' if reduccion > 0 else '+'}{abs(reduccion):.1f}%)"
                        )
                    else:
                        pbar.write(f"  ✅ {entrada.name} - {mensaje}")
                else:
                    fallidos += 1
                    pbar.write(f"  ❌ {entrada.name} - {mensaje}")

                pbar.update(1)

    # Resumen final
    print(f"\n{'=' * 60}")
    print("📊 RESUMEN")
    print(f"{'=' * 60}")
    print(f"  ✅ Exitosos: {exitosos}")
    print(f"  ❌ Fallidos: {fallidos}")

    if total_original > 0:
        reduccion_total = ((total_original - total_comprimido) / total_original) * 100
        ahorro = total_original - total_comprimido
        print(f"\n  📦 Tamaño original total:   {obtener_tamano_legible(total_original)}")
        print(f"  📦 Tamaño comprimido total: {obtener_tamano_legible(total_comprimido)}")
        print(f"  💾 Espacio ahorrado:        {obtener_tamano_legible(ahorro)} (-{reduccion_total:.1f}%)")

    if not sobrescribir:
        print(f"\n  📁 Archivos comprimidos en: {carpeta_salida}")
    else:
        print(f"\n  📁 Originales respaldados en: {carpeta_backup}")

    print(f"{'=' * 60}\n")


def main():
    parser = argparse.ArgumentParser(
        description="Comprime archivos PDF para reducir su tamaño.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Niveles de compresión disponibles:
  extremo  - Compresión extrema (40 dpi), tamaño mínimo absoluto
  screen   - Máxima compresión (72 dpi), ideal para pantalla
  ebook    - Buena compresión (150 dpi), ideal para eBooks [DEFAULT]
  printer  - Calidad media (300 dpi), para impresión
  prepress - Alta calidad (300 dpi), preimpresión profesional

Ejemplos:
  %(prog)s /home/usuario/documento.pdf
  %(prog)s /home/usuario/documentos/pdfs
  %(prog)s /home/usuario/pdfs --nivel screen
  %(prog)s /home/usuario/pdfs --sobrescribir
  %(prog)s /home/usuario/pdfs --paralelo 8
        """,
    )

    parser.add_argument("ruta", help="Ruta a un archivo PDF o carpeta con archivos PDF")

    parser.add_argument(
        "--nivel",
        "-n",
        choices=list(NIVELES_COMPRESION.keys()),
        default="ebook",
        help="Nivel de compresión (default: ebook)",
    )

    parser.add_argument(
        "--sobrescribir", "-s", action="store_true", help="Sobrescribir archivos originales (se hace backup automático)"
    )

    parser.add_argument(
        "--paralelo", "-p", type=int, default=4, help="Número de archivos a procesar en paralelo (default: 4)"
    )

    args = parser.parse_args()

    # Verificar requisitos
    verificar_ghostscript()

    # Procesar
    procesar_carpeta(args.ruta, nivel=args.nivel, sobrescribir=args.sobrescribir, paralelo=args.paralelo)


if __name__ == "__main__":
    main()
