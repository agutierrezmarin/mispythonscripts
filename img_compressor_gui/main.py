#!/usr/bin/env python3
"""
Punto de entrada de la aplicación gráfica de compresión de imágenes.

Requisitos:
    pip install pillow customtkinter

Uso:
    python3 main.py
"""

import sys
from pathlib import Path

# Añadir el directorio raíz del paquete al path para que los imports funcionen
sys.path.insert(0, str(Path(__file__).parent))


def _verificar_dependencias() -> None:
    """Comprueba las dependencias antes de arrancar la app."""
    faltantes = []

    try:
        import customtkinter  # noqa: F401
    except ImportError:
        faltantes.append("customtkinter")

    try:
        from PIL import Image  # noqa: F401
    except ImportError:
        faltantes.append("pillow")

    if faltantes:
        print("❌  Faltan dependencias necesarias:")
        for dep in faltantes:
            print(f"     - {dep}")
        print("\n   Instálalas con:")
        print(f"     pip install {' '.join(faltantes)}")
        sys.exit(1)


def main() -> None:
    _verificar_dependencias()

    import customtkinter as ctk
    from ui.app import App

    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")

    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
