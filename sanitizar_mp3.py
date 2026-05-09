#!/usr/bin/env python3
"""
Sanitizador de nombres de archivos MP3 para Android
Elimina caracteres problemáticos y acorta nombres largos
"""

import os
import re
import unicodedata
from pathlib import Path

# Configuración
MAX_NOMBRE = 50  # Longitud máxima del nombre (sin extensión)
CARACTERES_PROHIBIDOS = r'[<>:"/\\|?*\x00-\x1f]'
REEMPLAZOS = {
    'á': 'a', 'é': 'e', 'í': 'i', 'ó': 'o', 'ú': 'u',
    'Á': 'A', 'É': 'E', 'Í': 'I', 'Ó': 'O', 'Ú': 'U',
    'ñ': 'n', 'Ñ': 'N', 'ü': 'u', 'Ü': 'U',
    '&': 'y', '@': 'at', '#': '', '$': '', '%': '',
    '!': '', '¡': '', '¿': '', '?': '',
    '(': '', ')': '', '[': '', ']': '', '{': '', '}': '',
    "'": '', '"': '', '`': '', '´': '', '«': '', '»': '',
    '–': '-', '—': '-', '…': '', '·': '-',
    'ª': 'a', 'º': 'o', '°': '',
    '€': 'EUR', '£': 'GBP', '¥': 'JPY',
    '♪': '', '♫': '', '★': '', '☆': '', '♥': '', '❤': '',
    '→': '-', '←': '-', '↑': '', '↓': '',
    '©': '', '®': '', '™': '',
}


def sanitizar_nombre(nombre: str) -> str:
    """Limpia el nombre del archivo para compatibilidad con Android."""

    # Separar nombre y extensión
    base = Path(nombre).stem
    ext = Path(nombre).suffix.lower()

    # Aplicar reemplazos específicos
    for original, reemplazo in REEMPLAZOS.items():
        base = base.replace(original, reemplazo)

    # Normalizar unicode (descomponer y quitar diacríticos restantes)
    base = unicodedata.normalize('NFKD', base)
    base = ''.join(c for c in base if not unicodedata.combining(c))

    # Eliminar caracteres prohibidos en FAT32/Android
    base = re.sub(CARACTERES_PROHIBIDOS, '', base)

    # Reemplazar espacios múltiples y guiones múltiples
    base = re.sub(r'\s+', ' ', base)
    base = re.sub(r'-+', '-', base)
    base = re.sub(r'_+', '_', base)

    # Eliminar espacios al inicio/final y caracteres problemáticos
    base = base.strip(' .-_')

    # Truncar si es muy largo
    if len(base) > MAX_NOMBRE:
        base = base[:MAX_NOMBRE].strip(' .-_')

    # Si quedó vacío, usar nombre genérico
    if not base:
        base = 'archivo'

    return base + ext


def procesar_carpeta(ruta: str, simular: bool = True, recursivo: bool = True) -> dict:
    """Procesa todos los MP3 en la carpeta y subcarpetas."""

    carpeta = Path(ruta)
    if not carpeta.is_dir():
        print(f"Error: '{ruta}' no es una carpeta válida")
        return {}

    cambios = {}

    # Usar ** para recursivo o * para solo la carpeta actual
    patron = '**/*.mp3' if recursivo else '*.mp3'
    archivos_mp3 = list(carpeta.glob(patron)) + list(carpeta.glob(patron.upper()))

    print(f"\nEncontrados {len(archivos_mp3)} archivos MP3\n")
    print("=" * 70)

    for archivo in sorted(archivos_mp3):
        nombre_original = archivo.name
        nombre_nuevo = sanitizar_nombre(nombre_original)

        if nombre_original != nombre_nuevo:
            # Evitar colisiones
            destino = archivo.parent / nombre_nuevo
            contador = 1
            while destino.exists() and destino != archivo:
                base = Path(nombre_nuevo).stem
                ext = Path(nombre_nuevo).suffix
                nombre_nuevo = f"{base}_{contador}{ext}"
                destino = archivo.parent / nombre_nuevo
                contador += 1

            cambios[archivo] = destino

            # Mostrar ruta relativa para ubicar el archivo
            ruta_relativa = archivo.parent.relative_to(carpeta)
            if str(ruta_relativa) != '.':
                print(f"CARPETA: {ruta_relativa}/")
            print(f"ANTES:   {nombre_original}")
            print(f"DESPUÉS: {nombre_nuevo}")
            print("-" * 70)

    if not cambios:
        print("No se encontraron archivos que necesiten cambios.")
        return {}

    print(f"\nTotal: {len(cambios)} archivos a renombrar\n")

    if simular:
        print("MODO SIMULACIÓN - No se realizaron cambios")
        print("Ejecuta con --aplicar para renombrar los archivos")
    else:
        print("Aplicando cambios...")
        errores = []
        for origen, destino in cambios.items():
            try:
                origen.rename(destino)
                print(f"✓ {destino.name}")
            except Exception as e:
                errores.append((origen, str(e)))
                print(f"✗ Error: {origen.name} - {e}")

        print(f"\nCompletado: {len(cambios) - len(errores)} renombrados, {len(errores)} errores")

    return cambios


def main():
    import sys

    print("\n" + "=" * 70)
    print("SANITIZADOR DE NOMBRES MP3 PARA ANDROID")
    print("=" * 70)

    # Determinar modo
    aplicar = '--aplicar' in sys.argv
    no_recursivo = '--no-recursivo' in sys.argv
    args = [a for a in sys.argv[1:] if not a.startswith('--')]

    if not args:
        print("\nUso: python sanitizar_mp3.py <carpeta> [opciones]")
        print("\nOpciones:")
        print("  <carpeta>       Ruta a la carpeta con archivos MP3")
        print("  --aplicar       Ejecutar los cambios (sin esto solo simula)")
        print("  --no-recursivo  Solo procesar la carpeta, sin subcarpetas")
        print("\nEjemplo:")
        print("  python sanitizar_mp3.py ~/Música")
        print("  python sanitizar_mp3.py ~/Música --aplicar")
        print("  python sanitizar_mp3.py ~/Música --aplicar --no-recursivo")
        return

    ruta = args[0]
    procesar_carpeta(ruta, simular=not aplicar, recursivo=not no_recursivo)


if __name__ == '__main__':
    main()
