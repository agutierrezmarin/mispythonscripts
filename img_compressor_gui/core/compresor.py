"""
Motor de compresión de imágenes.

Diseño:
- Completamente independiente de la interfaz gráfica.
- Ejecuta la compresión en un hilo de fondo.
- Comunica resultados a través de una queue.Queue thread-safe.

Formato de mensajes en la cola:
  {"type": "start",     "total": int, "salida": str}
  {"type": "file_done", "name": str, "original": int, "compressed": int,
                        "success": bool, "message": str}
  {"type": "complete",  "stats": dict}
  {"type": "error",     "message": str}
"""

import os
import queue as q_module
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from PIL import Image

from core.config import FORMATOS_SOPORTADOS, NIVELES_CALIDAD


class CompresorEngine:
    """Motor de compresión — agnóstico de la interfaz gráfica."""

    def __init__(self, result_queue: q_module.Queue) -> None:
        self._queue      = result_queue
        self._stop_event = threading.Event()

    # ── API pública ───────────────────────────────────────────────────────────

    def stop(self) -> None:
        """Señaliza al motor para que detenga el procesamiento."""
        self._stop_event.set()

    def procesar(
        self,
        ruta:         str,
        calidad:      str,
        sobrescribir: bool,
        paralelo:     int,
        ancho_max:    int | None,
        recursivo:    bool,
    ) -> None:
        """
        Comprime las imágenes de `ruta` y envía resultados a la cola.
        Diseñado para ejecutarse en un hilo secundario.
        """
        ruta_path = Path(ruta).resolve()

        # 1. Listar imágenes ─────────────────────────────────────────────────
        if ruta_path.is_file():
            archivos = [ruta_path]
            carpeta  = ruta_path.parent
        else:
            carpeta = ruta_path
            patron  = "**/*" if recursivo else "*"
            archivos = [
                f for f in carpeta.glob(patron)
                if f.is_file() and f.suffix.lower() in FORMATOS_SOPORTADOS
            ]

        if not archivos:
            self._queue.put({
                "type":    "error",
                "message": "No se encontraron imágenes en la ruta seleccionada.",
            })
            return

        # 2. Preparar carpeta de salida ───────────────────────────────────────
        if sobrescribir:
            carpeta_salida = carpeta
            carpeta_backup = carpeta / "_originales_backup"
            carpeta_backup.mkdir(exist_ok=True)
        else:
            carpeta_salida = carpeta / "_comprimidas"
            carpeta_salida.mkdir(exist_ok=True)

        self._queue.put({
            "type":   "start",
            "total":  len(archivos),
            "salida": str(carpeta_salida),
        })

        # 3. Construir lista de tareas (entrada → salida) ─────────────────────
        tareas: list[tuple[Path, Path]] = []
        for img in archivos:
            if sobrescribir:
                shutil.copy2(img, carpeta_backup / img.name)
                salida = img
            else:
                if recursivo:
                    rel    = img.relative_to(carpeta)
                    salida = carpeta_salida / rel
                    salida.parent.mkdir(parents=True, exist_ok=True)
                else:
                    salida = carpeta_salida / img.name
            tareas.append((img, salida))

        # 4. Procesar en paralelo ─────────────────────────────────────────────
        total_orig = total_comp = exitosos = fallidos = 0

        with ThreadPoolExecutor(max_workers=paralelo) as executor:
            futuros = {
                executor.submit(self._comprimir_una, e, s, calidad, ancho_max): (e, s)
                for e, s in tareas
            }

            for futuro in as_completed(futuros):
                if self._stop_event.is_set():
                    executor.shutdown(wait=False, cancel_futures=True)
                    break

                entrada, _ = futuros[futuro]
                resultado  = futuro.result()

                if resultado is None:
                    break

                exito, tam_orig, tam_final, mensaje = resultado

                if exito:
                    exitosos   += 1
                    total_orig += tam_orig
                    total_comp += tam_final
                else:
                    fallidos += 1

                self._queue.put({
                    "type":       "file_done",
                    "name":       entrada.name,
                    "original":   tam_orig,
                    "compressed": tam_final,
                    "success":    exito,
                    "message":    mensaje,
                })

        self._queue.put({
            "type": "complete",
            "stats": {
                "exitosos":         exitosos,
                "fallidos":         fallidos,
                "total_original":   total_orig,
                "total_comprimido": total_comp,
                "carpeta_salida":   str(carpeta_salida),
            },
        })

    # ── Lógica interna ────────────────────────────────────────────────────────

    def _comprimir_una(
        self,
        entrada:  Path,
        salida:   Path,
        calidad:  str,
        ancho_max: int | None,
    ) -> tuple[bool, int, int, str] | None:
        """Comprime una imagen individual. Devuelve None si se solicitó parar."""
        if self._stop_event.is_set():
            return None

        try:
            tam_orig = os.path.getsize(entrada)
            cfg      = NIVELES_CALIDAD[calidad]
            ext      = entrada.suffix.lower()

            with Image.open(entrada) as img:
                # Redimensionar si supera el ancho máximo
                if ancho_max and img.width > ancho_max:
                    ratio = ancho_max / img.width
                    img   = img.resize((ancho_max, int(img.height * ratio)), Image.LANCZOS)

                if ext in (".jpg", ".jpeg"):
                    if img.mode in ("RGBA", "P"):
                        img = img.convert("RGB")
                    img.save(salida, format="JPEG",
                             quality=cfg["jpeg_quality"], optimize=True, progressive=True)

                elif ext == ".png":
                    img.save(salida, format="PNG",
                             optimize=True, compress_level=cfg["png_compress"])

                elif ext == ".webp":
                    img.save(salida, format="WEBP",
                             quality=cfg["webp_quality"], method=6)

                elif ext == ".bmp":
                    salida = salida.with_suffix(".png")
                    img.save(salida, format="PNG",
                             optimize=True, compress_level=cfg["png_compress"])

                elif ext in (".tiff", ".tif"):
                    img.save(salida, format="TIFF", compression="tiff_lzw")

            tam_final = os.path.getsize(salida)

            # Si la compresión no redujo el tamaño, conservar el original
            if tam_final >= tam_orig:
                shutil.copy2(entrada, salida)
                tam_final = tam_orig

            return True, tam_orig, tam_final, "OK"

        except Exception as exc:
            return False, 0, 0, str(exc)
