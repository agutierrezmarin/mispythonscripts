#!/usr/bin/env python3
"""
Script para comprimir/reducir el tamaño de imágenes en una carpeta específica.
Usa Pillow para optimizar JPEGs, PNGs y WebPs.

Requisitos:
    pip install pillow tqdm

Uso:
    python3 comprimir_imagenes.py /ruta/a/tu/carpeta
    python3 comprimir_imagenes.py /ruta/a/tu/carpeta --calidad alta    # menos compresión
    python3 comprimir_imagenes.py /ruta/a/tu/carpeta --calidad baja    # más compresión
    python3 comprimir_imagenes.py /ruta/a/tu/carpeta --sobrescribir
    python3 comprimir_imagenes.py /ruta/a/tu/carpeta --ancho 1920      # redimensionar también
"""

import argparse
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    print("❌ Error: Pillow no está instalado.")
    print("   Instálalo con: pip install pillow")
    sys.exit(1)

try:
    from tqdm import tqdm
except ImportError:
    print("❌ Error: tqdm no está instalado.")
    print("   Instálalo con: pip install tqdm")
    sys.exit(1)


FORMATOS_SOPORTADOS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".tif"}

NIVELES_CALIDAD = {
    "maxima": {
        "descripcion": "Máxima calidad (95%) - menor compresión",
        "jpeg_quality": 95,
        "webp_quality": 95,
        "png_compress": 1,
    },
    "alta": {
        "descripcion": "Alta calidad (85%) - buena para fotografías",
        "jpeg_quality": 85,
        "webp_quality": 85,
        "png_compress": 6,
    },
    "media": {
        "descripcion": "Calidad media (75%) - balance calidad/tamaño [default]",
        "jpeg_quality": 75,
        "webp_quality": 75,
        "png_compress": 7,
    },
    "baja": {
        "descripcion": "Calidad baja (60%) - máxima compresión",
        "jpeg_quality": 60,
        "webp_quality": 60,
        "png_compress": 9,
    },
}


def obtener_tamano_legible(bytes_size):
    """Convierte bytes a formato legible (KB, MB, GB)."""
    for unidad in ["B", "KB", "MB", "GB"]:
        if bytes_size < 1024:
            return f"{bytes_size:.2f} {unidad}"
        bytes_size /= 1024
    return f"{bytes_size:.2f} TB"


def redimensionar_si_necesario(img, ancho_max):
    """Redimensiona la imagen si supera el ancho máximo, manteniendo proporción."""
    if ancho_max and img.width > ancho_max:
        ratio = ancho_max / img.width
        nuevo_alto = int(img.height * ratio)
        return img.resize((ancho_max, nuevo_alto), Image.LANCZOS)
    return img


def comprimir_imagen(archivo_entrada, archivo_salida, calidad="media", ancho_max=None):
    """
    Comprime una imagen y la guarda en la ruta de salida.

    Args:
        archivo_entrada: Ruta a la imagen original
        archivo_salida: Ruta donde guardar la imagen comprimida
        calidad: Nivel de calidad (maxima, alta, media, baja)
        ancho_max: Ancho máximo en píxeles (None = sin redimensionar)

    Returns:
        tuple: (éxito, tamaño_original, tamaño_final, mensaje)
    """
    try:
        tamano_original = os.path.getsize(archivo_entrada)
        config = NIVELES_CALIDAD[calidad]
        ext = archivo_entrada.suffix.lower()

        with Image.open(archivo_entrada) as img:
            # Redimensionar si es necesario
            img = redimensionar_si_necesario(img, ancho_max)

            # Guardar según formato
            if ext in (".jpg", ".jpeg"):
                # Convertir a RGB si tiene canal alpha (e.g. RGBA PNG abierto como JPG)
                if img.mode in ("RGBA", "P"):
                    img = img.convert("RGB")
                img.save(
                    archivo_salida,
                    format="JPEG",
                    quality=config["jpeg_quality"],
                    optimize=True,
                    progressive=True,
                )

            elif ext == ".png":
                img.save(
                    archivo_salida,
                    format="PNG",
                    optimize=True,
                    compress_level=config["png_compress"],
                )

            elif ext == ".webp":
                img.save(
                    archivo_salida,
                    format="WEBP",
                    quality=config["webp_quality"],
                    method=6,
                )

            elif ext == ".bmp":
                # BMP no tiene compresión nativa, convertir a PNG
                salida_png = archivo_salida.with_suffix(".png")
                img.save(salida_png, format="PNG", optimize=True, compress_level=config["png_compress"])
                archivo_salida = salida_png

            elif ext in (".tiff", ".tif"):
                img.save(archivo_salida, format="TIFF", compression="tiff_lzw")

        tamano_final = os.path.getsize(archivo_salida)

        # Si el archivo comprimido es más grande, mantener el original
        if tamano_final >= tamano_original:
            shutil.copy2(archivo_entrada, archivo_salida)
            tamano_final = tamano_original
            return (True, tamano_original, tamano_final, "Sin mejora (se mantiene original)")

        return (True, tamano_original, tamano_final, "OK")

    except Exception as e:
        return (False, 0, 0, str(e))


def procesar_carpeta(ruta, calidad="media", sobrescribir=False, paralelo=4, ancho_max=None, recursivo=False):
    """
    Procesa imágenes en una carpeta o un archivo individual.

    Args:
        ruta: Ruta a la carpeta con imágenes o a una imagen individual
        calidad: Nivel de calidad
        sobrescribir: Si True, sobrescribe los originales (con backup)
        paralelo: Número de procesos paralelos
        ancho_max: Ancho máximo en píxeles para redimensionar
        recursivo: Si True, busca imágenes en subcarpetas también
    """
    ruta = Path(ruta).resolve()

    if not ruta.exists():
        print(f"❌ Error: '{ruta}' no existe.")
        sys.exit(1)

    # Determinar si es archivo o carpeta
    if ruta.is_file():
        if ruta.suffix.lower() not in FORMATOS_SOPORTADOS:
            print(f"❌ Error: '{ruta}' no es un formato soportado.")
            print(f"   Formatos soportados: {', '.join(sorted(FORMATOS_SOPORTADOS))}")
            sys.exit(1)
        archivos = [ruta]
        carpeta = ruta.parent
    else:
        carpeta = ruta
        patron = "**/*" if recursivo else "*"
        archivos = [
            f
            for f in carpeta.glob(patron)
            if f.is_file() and f.suffix.lower() in FORMATOS_SOPORTADOS
        ]

    if not archivos:
        print(f"⚠️  No se encontraron imágenes en '{carpeta}'")
        print(f"   Formatos soportados: {', '.join(sorted(FORMATOS_SOPORTADOS))}")
        sys.exit(0)

    # Crear carpeta de salida
    if sobrescribir:
        carpeta_salida = carpeta
        carpeta_backup = carpeta / "_originales_backup"
        carpeta_backup.mkdir(exist_ok=True)
    else:
        carpeta_salida = carpeta / "_comprimidas"
        carpeta_salida.mkdir(exist_ok=True)

    print(f"  ┌─────────────────────────────────────────────────────────┐")
    print(f"  │  CONFIGURACIÓN                                          │")
    print(f"  └─────────────────────────────────────────────────────────┘")
    print(f"  📁 Carpeta   : {carpeta}")
    print(f"  🖼️  Imágenes  : {len(archivos)}")
    print(f"  🎯 Calidad   : {calidad}  —  {NIVELES_CALIDAD[calidad]['descripcion']}")
    if ancho_max:
        print(f"  📐 Ancho máx : {ancho_max}px")
    print(f"  💾 Salida    : {carpeta_salida}")
    print()

    # Preparar tareas
    tareas = []
    for img_path in archivos:
        if sobrescribir:
            backup_path = carpeta_backup / img_path.name
            shutil.copy2(img_path, backup_path)
            salida = img_path
        else:
            # Preservar estructura de subcarpetas si es recursivo
            if recursivo:
                rel = img_path.relative_to(carpeta)
                salida = carpeta_salida / rel
                salida.parent.mkdir(parents=True, exist_ok=True)
            else:
                salida = carpeta_salida / img_path.name
        tareas.append((img_path, salida))

    # Estadísticas
    total_original = 0
    total_comprimido = 0
    exitosos = 0
    fallidos = 0

    print("Procesando imágenes...\n")

    with tqdm(
        total=len(tareas),
        desc="🖼️  Comprimiendo",
        unit="imagen",
        bar_format="{l_bar}{bar:30}{r_bar}{bar:-10b}",
        colour="cyan",
    ) as pbar:
        with ThreadPoolExecutor(max_workers=paralelo) as executor:
            futuros = {
                executor.submit(comprimir_imagen, entrada, salida, calidad, ancho_max): (entrada, salida)
                for entrada, salida in tareas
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
                            f"     {obtener_tamano_legible(tam_orig)} → {obtener_tamano_legible(tam_final)} (-{reduccion:.1f}%)"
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
        print(f"\n  📁 Imágenes comprimidas en: {carpeta_salida}")
    else:
        print(f"\n  📁 Originales respaldados en: {carpeta_backup}")

    print(f"{'=' * 60}\n")


BANNER = r"""
  ╔══════════════════════════════════════════════════════════╗
  ║         🖼️   COMPRESOR DE IMÁGENES  v1.0                 ║
  ╚══════════════════════════════════════════════════════════╝"""

DESCRIPCION = """
  Reduce el tamaño de tus imágenes sin perder calidad visible.
  Procesa JPG, PNG, WebP, BMP y TIFF de forma rápida y segura.
"""

GUIA_USO = """
  ┌─────────────────────────────────────────────────────────┐
  │  USO BÁSICO                                             │
  └─────────────────────────────────────────────────────────┘

    python3 comprimir_imagenes.py  <ruta>  [opciones]

    <ruta>  puede ser una carpeta o una imagen individual.

  ┌─────────────────────────────────────────────────────────┐
  │  OPCIONES                                               │
  └─────────────────────────────────────────────────────────┘

    -c, --calidad  NIVEL   Nivel de compresión:
                             maxima  → calidad 95%  (menos compresión)
                             alta    → calidad 85%  (fotos de buena calidad)
                             media   → calidad 75%  [POR DEFECTO]
                             baja    → calidad 60%  (máxima compresión)

    -a, --ancho    PIXELES  Redimensiona al ancho indicado, manteniendo
                            la proporción original. Ej: --ancho 1920

    -s, --sobrescribir      Reemplaza los archivos originales.
                            Se hace un backup automático en _originales_backup/

    -r, --recursivo         Incluye imágenes en subcarpetas.

    -p, --paralelo  N       Imágenes procesadas al mismo tiempo (default: 4).

  ┌─────────────────────────────────────────────────────────┐
  │  EJEMPLOS                                               │
  └─────────────────────────────────────────────────────────┘

    # Comprimir todas las imágenes de una carpeta (calidad media)
    python3 comprimir_imagenes.py /home/usuario/fotos

    # Comprimir una sola imagen con alta calidad
    python3 comprimir_imagenes.py /home/usuario/foto.jpg --calidad alta

    # Redimensionar a 1920px de ancho y comprimir
    python3 comprimir_imagenes.py /home/usuario/fotos --ancho 1920

    # Sobrescribir originales (con backup automático)
    python3 comprimir_imagenes.py /home/usuario/fotos --sobrescribir

    # Buscar también en subcarpetas
    python3 comprimir_imagenes.py /home/usuario/fotos --recursivo

  ┌─────────────────────────────────────────────────────────┐
  │  RESULTADO                                              │
  └─────────────────────────────────────────────────────────┘

    Por defecto, las imágenes comprimidas se guardan en:
      <carpeta_original>/_comprimidas/

    Los originales NO se modifican a menos que uses --sobrescribir.

  ─────────────────────────────────────────────────────────"""


def mostrar_bienvenida():
    """Muestra el banner y la guía de uso completa."""
    print(BANNER)
    print(DESCRIPCION)
    print(GUIA_USO)


def main():
    print(BANNER)
    print(DESCRIPCION)

    # Si no se pasan argumentos, mostrar guía completa y salir
    if len(sys.argv) == 1:
        print(GUIA_USO)
        sys.exit(0)

    parser = argparse.ArgumentParser(
        description="Comprime imágenes para reducir su tamaño.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=False,
        epilog=GUIA_USO,
    )

    parser.add_argument(
        "-h", "--help",
        action="store_true",
        help="Muestra esta ayuda y sale",
    )

    parser.add_argument("ruta", nargs="?", default=None, help="Ruta a una imagen o carpeta con imágenes")

    parser.add_argument(
        "--calidad",
        "-c",
        choices=list(NIVELES_CALIDAD.keys()),
        default="media",
        help="Nivel de calidad/compresión (default: media)",
    )

    parser.add_argument(
        "--ancho",
        "-a",
        type=int,
        default=None,
        metavar="PIXELES",
        help="Ancho máximo en píxeles (redimensiona manteniendo proporción)",
    )

    parser.add_argument(
        "--sobrescribir",
        "-s",
        action="store_true",
        help="Sobrescribir archivos originales (se hace backup automático)",
    )

    parser.add_argument(
        "--recursivo",
        "-r",
        action="store_true",
        help="Buscar imágenes en subcarpetas también",
    )

    parser.add_argument(
        "--paralelo",
        "-p",
        type=int,
        default=4,
        help="Número de imágenes a procesar en paralelo (default: 4)",
    )

    args = parser.parse_args()

    if args.help or args.ruta is None:
        print(GUIA_USO)
        sys.exit(0)

    procesar_carpeta(
        args.ruta,
        calidad=args.calidad,
        sobrescribir=args.sobrescribir,
        paralelo=args.paralelo,
        ancho_max=args.ancho,
        recursivo=args.recursivo,
    )


if __name__ == "__main__":
    main()
