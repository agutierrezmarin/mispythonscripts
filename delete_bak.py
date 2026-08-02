#!/usr/bin/env python3
"""
Script para buscar y eliminar archivos .bak en un directorio y sus subcarpetas.
"""

import os
import sys
import argparse


def find_bak_files(directory):
    """Busca todos los archivos .bak en el directorio y subcarpetas."""
    bak_files = []
    for root, _, files in os.walk(directory):
        for file in files:
            if file.endswith(".bak"):
                bak_files.append(os.path.join(root, file))
    return bak_files


def delete_bak_files(directory, dry_run=False):
    bak_files = find_bak_files(directory)

    if not bak_files:
        print("No se encontraron archivos .bak.")
        return

    print(f"Se encontraron {len(bak_files)} archivo(s) .bak:\n")
    for f in bak_files:
        print(f"  {f}")

    if dry_run:
        print("\n[Modo simulación] No se eliminó ningún archivo.")
        return

    print()
    confirm = input("¿Deseas eliminar estos archivos? (s/n): ").strip().lower()
    if confirm != "s":
        print("Operación cancelada.")
        return

    deleted, errors = 0, 0
    for f in bak_files:
        try:
            os.remove(f)
            print(f"  Eliminado: {f}")
            deleted += 1
        except OSError as e:
            print(f"  Error al eliminar {f}: {e}")
            errors += 1

    print(f"\nResumen: {deleted} eliminado(s), {errors} error(es).")


def main():
    parser = argparse.ArgumentParser(
        description="Busca y elimina archivos .bak en un directorio y sus subcarpetas."
    )
    parser.add_argument("directorio", help="Directorio donde buscar archivos .bak")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Solo muestra los archivos sin eliminarlos",
    )
    args = parser.parse_args()

    if not os.path.isdir(args.directorio):
        print(f"Error: '{args.directorio}' no es un directorio válido.")
        sys.exit(1)

    delete_bak_files(args.directorio, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
