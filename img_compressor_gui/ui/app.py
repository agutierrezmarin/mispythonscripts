"""
Ventana principal de la aplicación.

Responsabilidades:
- Crear y disponer los dos paneles (config y progreso)
- Arrancar y detener la compresión en un hilo de fondo
- Leer la queue de resultados del motor y actualizar la UI
- Mediar entre PanelConfig y PanelProgreso sin que se conozcan entre sí
"""

import queue
import threading
import tkinter.messagebox as messagebox
import subprocess
import sys
from pathlib import Path

import customtkinter as ctk

from core.compresor import CompresorEngine
from ui.panel_config   import PanelConfig
from ui.panel_progreso import PanelProgreso


class App(ctk.CTk):
    """Ventana principal de la aplicación."""

    TITULO = "Compresor de Imágenes"
    ANCHO  = 980
    ALTO   = 660

    def __init__(self) -> None:
        super().__init__()
        self.title(self.TITULO)
        self.geometry(f"{self.ANCHO}x{self.ALTO}")
        self.minsize(820, 540)

        self._queue  : queue.Queue            = queue.Queue()
        self._engine : CompresorEngine | None = None
        self._thread : threading.Thread | None = None
        self._ultima_salida: str = ""

        self._build()

    # ── Construcción de la UI ─────────────────────────────────────────────────

    def _build(self) -> None:
        # ── Encabezado ────────────────────────────────────────────────────────
        header = ctk.CTkFrame(self, height=58, corner_radius=0)
        header.pack(fill="x")
        header.pack_propagate(False)

        ctk.CTkLabel(
            header,
            text="🖼️  Compresor de Imágenes",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(side="left", padx=18, pady=12)

        ctk.CTkLabel(
            header,
            text="Optimiza imágenes sin pérdida visible de calidad",
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray65"),
        ).pack(side="left", padx=6)

        # Toggle dark / light
        ctk.CTkOptionMenu(
            header,
            values=["Dark", "Light", "System"],
            width=105,
            command=ctk.set_appearance_mode,
        ).pack(side="right", padx=18)

        # Botón "Abrir carpeta de salida"
        self._btn_abrir = ctk.CTkButton(
            header,
            text="📂 Abrir salida",
            width=120,
            fg_color=("gray70", "gray30"),
            hover_color=("gray60", "gray40"),
            state="disabled",
            command=self._abrir_carpeta_salida,
        )
        self._btn_abrir.pack(side="right", padx=4)

        # ── Cuerpo ────────────────────────────────────────────────────────────
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=12)

        # Panel izquierdo (anchura fija)
        self._panel_config = PanelConfig(
            body,
            on_start=self._iniciar,
            on_stop=self._detener,
            width=310,
        )
        self._panel_config.pack(side="left", fill="y", padx=(0, 0))
        self._panel_config.pack_propagate(False)

        # Separador vertical
        ctk.CTkFrame(body, width=1, fg_color=("gray80", "gray28")).pack(
            side="left", fill="y", padx=12, pady=4
        )

        # Panel derecho (flexible)
        self._panel_progreso = PanelProgreso(body)
        self._panel_progreso.pack(side="left", fill="both", expand=True)

        # ── Barra de estado ───────────────────────────────────────────────────
        statusbar = ctk.CTkFrame(self, height=28, corner_radius=0,
                                 fg_color=("gray85", "gray18"))
        statusbar.pack(fill="x", side="bottom")
        statusbar.pack_propagate(False)

        self._lbl_status = ctk.CTkLabel(
            statusbar,
            text="  Listo",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray60"),
            anchor="w",
        )
        self._lbl_status.pack(side="left", fill="x", expand=True, padx=8)

        ctk.CTkLabel(
            statusbar,
            text="pillow + customtkinter",
            font=ctk.CTkFont(size=10),
            text_color=("gray55", "gray50"),
        ).pack(side="right", padx=12)

    # ── Acciones principales ──────────────────────────────────────────────────

    def _iniciar(self, config: dict) -> None:
        """Lanza la compresión en un hilo de fondo."""
        self._panel_progreso.reset()
        self._panel_config.set_running(True)
        self._btn_abrir.configure(state="disabled")
        self._lbl_status.configure(text="  Comprimiendo…")

        self._queue  = queue.Queue()
        self._engine = CompresorEngine(self._queue)

        self._thread = threading.Thread(
            target=self._engine.procesar,
            kwargs=config,
            daemon=True,
        )
        self._thread.start()
        self._poll()

    def _detener(self) -> None:
        """Solicita al motor que se detenga."""
        if self._engine:
            self._engine.stop()
        self._lbl_status.configure(text="  Deteniéndose…")

    def _abrir_carpeta_salida(self) -> None:
        """Abre la carpeta de salida en el explorador de archivos."""
        if not self._ultima_salida:
            return
        ruta = Path(self._ultima_salida)
        if not ruta.exists():
            return
        if sys.platform.startswith("linux"):
            subprocess.Popen(["xdg-open", str(ruta)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(ruta)])
        else:
            subprocess.Popen(["explorer", str(ruta)])

    # ── Cola de mensajes ─────────────────────────────────────────────────────

    def _poll(self) -> None:
        """Lee la cola de resultados cada 80 ms y actualiza la UI."""
        try:
            while True:
                msg = self._queue.get_nowait()
                self._manejar_mensaje(msg)
        except queue.Empty:
            pass

        if self._thread and self._thread.is_alive():
            self.after(80, self._poll)

    def _manejar_mensaje(self, msg: dict) -> None:
        tipo = msg["type"]

        if tipo == "start":
            self._panel_progreso.set_total(msg["total"])
            self._ultima_salida = msg.get("salida", "")
            self._lbl_status.configure(
                text=f"  Comprimiendo {msg['total']} imágenes…"
            )

        elif tipo == "file_done":
            self._panel_progreso.add_file_result(
                name       = msg["name"],
                original   = msg["original"],
                compressed = msg["compressed"],
                success    = msg["success"],
                message    = msg["message"],
            )

        elif tipo == "complete":
            stats = msg["stats"]
            self._panel_progreso.show_summary(stats)
            self._panel_config.set_running(False)
            self._btn_abrir.configure(state="normal")
            self._lbl_status.configure(
                text=f"  Listo — {stats['exitosos']} imágenes comprimidas"
            )

        elif tipo == "error":
            self._panel_config.set_running(False)
            self._lbl_status.configure(text="  Error")
            messagebox.showerror(
                "Error",
                msg["message"],
                parent=self,
            )
