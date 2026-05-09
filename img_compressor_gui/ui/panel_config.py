"""
Panel izquierdo de configuración.

Responsabilidades:
- Selección de ruta (carpeta o imagen individual)
- Selección de nivel de calidad
- Opciones de redimensionado, sobrescritura y procesamiento paralelo
- Invocar callbacks on_start / on_stop hacia la ventana principal
"""

from tkinter import filedialog
from typing import Callable

import customtkinter as ctk

from core.config import NIVELES_CALIDAD, PARALELO_DEFAULT, PARALELO_MAX, PARALELO_MIN


class PanelConfig(ctk.CTkFrame):
    """Panel izquierdo: configuración de la compresión."""

    def __init__(
        self,
        parent,
        on_start: Callable[[dict], None],
        on_stop:  Callable[[], None],
        **kwargs,
    ) -> None:
        super().__init__(parent, **kwargs)
        self._on_start = on_start
        self._on_stop  = on_stop
        self._running  = False
        self._build()

    # ── Construcción de la UI ─────────────────────────────────────────────────

    def _build(self) -> None:
        self.configure(fg_color="transparent")

        # Título del panel
        ctk.CTkLabel(
            self,
            text="⚙️  Configuración",
            font=ctk.CTkFont(size=15, weight="bold"),
        ).pack(anchor="w", pady=(0, 10))

        # ── Origen ───────────────────────────────────────────────────────────
        self._seccion("📁  Origen")

        self._ruta_var = ctk.StringVar()
        ruta_row = ctk.CTkFrame(self, fg_color="transparent")
        ruta_row.pack(fill="x", pady=(4, 0))

        self._entry_ruta = ctk.CTkEntry(
            ruta_row,
            textvariable=self._ruta_var,
            placeholder_text="Ruta de la carpeta o imagen…",
        )
        self._entry_ruta.pack(side="left", fill="x", expand=True, padx=(0, 4))

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", pady=(4, 0))

        ctk.CTkButton(
            btn_row, text="📂 Carpeta", width=110,
            command=self._elegir_carpeta,
        ).pack(side="left", padx=(0, 4))

        ctk.CTkButton(
            btn_row, text="🖼️ Imagen", width=110,
            fg_color=("gray70", "gray30"),
            hover_color=("gray60", "gray40"),
            command=self._elegir_imagen,
        ).pack(side="left")

        self._recursivo_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            self,
            text="Incluir subcarpetas",
            variable=self._recursivo_var,
        ).pack(anchor="w", pady=(8, 0))

        # ── Calidad ──────────────────────────────────────────────────────────
        self._seccion("🎯  Calidad")

        self._calidad_var = ctk.StringVar(value="media")
        for clave, cfg in NIVELES_CALIDAD.items():
            ctk.CTkRadioButton(
                self,
                text=cfg["etiqueta"],
                variable=self._calidad_var,
                value=clave,
            ).pack(anchor="w", pady=2)

        # ── Redimensionar ────────────────────────────────────────────────────
        self._seccion("📐  Ancho máximo  (opcional)")

        self._ancho_activo_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            self,
            text="Redimensionar imágenes",
            variable=self._ancho_activo_var,
            command=self._toggle_ancho,
        ).pack(anchor="w", pady=(4, 0))

        ancho_row = ctk.CTkFrame(self, fg_color="transparent")
        ancho_row.pack(anchor="w", pady=(4, 0))

        self._ancho_var = ctk.StringVar(value="1920")
        self._entry_ancho = ctk.CTkEntry(
            ancho_row,
            textvariable=self._ancho_var,
            placeholder_text="Píxeles",
            state="disabled",
            width=100,
        )
        self._entry_ancho.pack(side="left")
        ctk.CTkLabel(ancho_row, text=" px", text_color=("gray50", "gray60")).pack(side="left")

        # ── Salida ───────────────────────────────────────────────────────────
        self._seccion("💾  Salida")

        self._sobrescribir_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            self,
            text="Sobrescribir originales\n(backup automático en _originales_backup/)",
            variable=self._sobrescribir_var,
        ).pack(anchor="w", pady=(4, 0))

        # ── Procesamiento ─────────────────────────────────────────────────────
        self._seccion("⚡  Hilos paralelos")

        self._paralelo_var = ctk.IntVar(value=PARALELO_DEFAULT)

        slider_row = ctk.CTkFrame(self, fg_color="transparent")
        slider_row.pack(fill="x", pady=(4, 0))

        self._slider = ctk.CTkSlider(
            slider_row,
            from_=PARALELO_MIN,
            to=PARALELO_MAX,
            number_of_steps=PARALELO_MAX - PARALELO_MIN,
            variable=self._paralelo_var,
            command=self._actualizar_lbl_paralelo,
        )
        self._slider.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self._lbl_paralelo = ctk.CTkLabel(slider_row, text=f"{PARALELO_DEFAULT}", width=24)
        self._lbl_paralelo.pack(side="left")
        ctk.CTkLabel(slider_row, text="hilos", text_color=("gray50", "gray60")).pack(side="left", padx=(2, 0))

        # ── Botón principal ──────────────────────────────────────────────────
        self._btn_default_color = None  # Se captura tras crearlo
        self._btn = ctk.CTkButton(
            self,
            text="▶  Comprimir",
            font=ctk.CTkFont(size=14, weight="bold"),
            height=44,
            command=self._click_btn,
        )
        self._btn.pack(fill="x", pady=(20, 0))
        self._btn_default_color = self._btn.cget("fg_color")

        # Nota informativa
        self._lbl_nota = ctk.CTkLabel(
            self,
            text="Las imágenes se guardan en  _comprimidas/\nsalvo que actives 'Sobrescribir'.",
            font=ctk.CTkFont(size=10),
            text_color=("gray50", "gray55"),
            justify="left",
        )
        self._lbl_nota.pack(anchor="w", pady=(8, 0))

    def _seccion(self, titulo: str) -> None:
        """Dibuja un separador con título de sección."""
        frame = ctk.CTkFrame(self, fg_color="transparent")
        frame.pack(fill="x", pady=(14, 2))

        ctk.CTkLabel(
            frame,
            text=titulo,
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=("gray40", "gray65"),
        ).pack(side="left")

        ctk.CTkFrame(
            frame, height=1, fg_color=("gray75", "gray35")
        ).pack(side="left", fill="x", expand=True, padx=(8, 0), pady=(2, 0))

    # ── Eventos ──────────────────────────────────────────────────────────────

    def _elegir_carpeta(self) -> None:
        ruta = filedialog.askdirectory(title="Seleccionar carpeta de imágenes")
        if ruta:
            self._ruta_var.set(ruta)
            self._entry_ruta.configure(border_color=("gray65", "gray35"))

    def _elegir_imagen(self) -> None:
        ruta = filedialog.askopenfilename(
            title="Seleccionar imagen",
            filetypes=[
                ("Imágenes", "*.jpg *.jpeg *.png *.webp *.bmp *.tiff *.tif"),
                ("Todos los archivos", "*.*"),
            ],
        )
        if ruta:
            self._ruta_var.set(ruta)
            self._entry_ruta.configure(border_color=("gray65", "gray35"))

    def _toggle_ancho(self) -> None:
        estado = "normal" if self._ancho_activo_var.get() else "disabled"
        self._entry_ancho.configure(state=estado)

    def _actualizar_lbl_paralelo(self, valor) -> None:
        self._lbl_paralelo.configure(text=str(int(valor)))

    def _click_btn(self) -> None:
        if self._running:
            self._on_stop()
            return

        ruta = self._ruta_var.get().strip()
        if not ruta:
            self._entry_ruta.configure(border_color="#e74c3c")
            return

        self._entry_ruta.configure(border_color=("gray65", "gray35"))
        self._on_start(self.get_config())

    # ── API pública ───────────────────────────────────────────────────────────

    def get_config(self) -> dict:
        """Devuelve la configuración actual como diccionario."""
        ancho = None
        if self._ancho_activo_var.get():
            try:
                ancho = int(self._ancho_var.get())
            except ValueError:
                ancho = None

        return {
            "ruta":         self._ruta_var.get().strip(),
            "calidad":      self._calidad_var.get(),
            "ancho_max":    ancho,
            "sobrescribir": self._sobrescribir_var.get(),
            "recursivo":    self._recursivo_var.get(),
            "paralelo":     int(self._paralelo_var.get()),
        }

    def set_running(self, running: bool) -> None:
        """Bloquea o desbloquea la UI según si la compresión está activa."""
        self._running = running

        if running:
            self._btn.configure(
                text="⏹  Detener",
                fg_color=("#c0392b", "#922b21"),
                hover_color=("#e74c3c", "#b03a2e"),
            )
            for widget in (self._entry_ruta, self._entry_ancho, self._slider):
                widget.configure(state="disabled")
        else:
            self._btn.configure(
                text="▶  Comprimir",
                fg_color=self._btn_default_color,
                hover_color=None,
            )
            self._entry_ruta.configure(state="normal")
            self._slider.configure(state="normal")
            if self._ancho_activo_var.get():
                self._entry_ancho.configure(state="normal")
