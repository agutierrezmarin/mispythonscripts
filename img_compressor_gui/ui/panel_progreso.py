"""
Panel derecho de progreso y resultados.

Responsabilidades:
- Mostrar la barra de progreso y porcentaje
- Listar los archivos procesados con su resultado
- Mostrar el resumen final con estadísticas
- Gestionar los estados: espera / procesando / completado
"""

import customtkinter as ctk

from utils.helpers import obtener_tamano_legible


class PanelProgreso(ctk.CTkFrame):
    """Panel derecho: barra de progreso, lista de archivos y resumen."""

    COLOR_OK      = "#2ecc71"
    COLOR_ERROR   = "#e74c3c"
    COLOR_SIN_CAM = ("gray55", "gray60")

    def __init__(self, parent, **kwargs) -> None:
        super().__init__(parent, **kwargs)
        self._total   = 0
        self._current = 0
        self._build()

    # ── Construcción de la UI ─────────────────────────────────────────────────

    def _build(self) -> None:
        self.configure(fg_color="transparent")

        # Título
        ctk.CTkLabel(
            self,
            text="📊  Progreso",
            font=ctk.CTkFont(size=15, weight="bold"),
        ).pack(anchor="w", pady=(0, 10))

        # ── Barra de progreso ─────────────────────────────────────────────────
        self._lbl_estado = ctk.CTkLabel(
            self,
            text="Configura los parámetros y pulsa  ▶ Comprimir",
            font=ctk.CTkFont(size=12),
            text_color=("gray45", "gray65"),
        )
        self._lbl_estado.pack(anchor="w")

        barra_row = ctk.CTkFrame(self, fg_color="transparent")
        barra_row.pack(fill="x", pady=(4, 2))

        self._barra = ctk.CTkProgressBar(barra_row, height=14)
        self._barra.set(0)
        self._barra.pack(side="left", fill="x", expand=True)

        self._lbl_pct = ctk.CTkLabel(
            barra_row,
            text="0 %",
            font=ctk.CTkFont(size=11),
            width=42,
        )
        self._lbl_pct.pack(side="left", padx=(8, 0))

        # ── Sección: lista de archivos ────────────────────────────────────────
        self._hdr_lista = ctk.CTkLabel(
            self,
            text="Archivos procesados",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=("gray40", "gray65"),
        )
        self._hdr_lista.pack(anchor="w", pady=(14, 4))
        self._hdr_lista.pack_forget()

        # Placeholder (visible cuando no hay nada que mostrar)
        self._placeholder = ctk.CTkLabel(
            self,
            text="Los archivos procesados aparecerán aquí.",
            font=ctk.CTkFont(size=12),
            text_color=("gray55", "gray50"),
        )
        self._placeholder.pack(expand=True)

        # Lista scrollable (oculta inicialmente)
        self._lista = ctk.CTkScrollableFrame(self)
        self._lista.pack_forget()

        # ── Resumen final (oculto inicialmente) ───────────────────────────────
        self._frame_resumen = ctk.CTkFrame(self, corner_radius=10)
        self._frame_resumen.pack_forget()

        ctk.CTkLabel(
            self._frame_resumen,
            text="📋  Resumen",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).pack(anchor="w", padx=14, pady=(10, 4))

        self._lbl_resumen = ctk.CTkLabel(
            self._frame_resumen,
            text="",
            font=ctk.CTkFont(size=12),
            justify="left",
        )
        self._lbl_resumen.pack(anchor="w", padx=14, pady=(0, 10))

    # ── API pública ───────────────────────────────────────────────────────────

    def reset(self) -> None:
        """Limpia el panel y vuelve al estado de espera."""
        self._total   = 0
        self._current = 0

        self._barra.set(0)
        self._lbl_pct.configure(text="0 %")
        self._lbl_estado.configure(
            text="Configura los parámetros y pulsa  ▶ Comprimir",
            text_color=("gray45", "gray65"),
        )

        # Vaciar lista
        for widget in self._lista.winfo_children():
            widget.destroy()

        # Restaurar visibilidad
        self._hdr_lista.pack_forget()
        self._lista.pack_forget()
        self._frame_resumen.pack_forget()
        self._placeholder.pack(expand=True)

    def set_total(self, total: int) -> None:
        """Informa el total de archivos a procesar y activa la lista."""
        self._total = total
        self._barra.set(0)
        self._lbl_pct.configure(text="0 %")
        self._lbl_estado.configure(
            text=f"Procesando…  0 / {total}",
            text_color=("gray45", "gray65"),
        )

        # Ocultar placeholder y mostrar lista
        self._placeholder.pack_forget()
        self._hdr_lista.pack(anchor="w", pady=(14, 4))
        self._lista.pack(fill="both", expand=True)

    def add_file_result(
        self,
        name:       str,
        original:   int,
        compressed: int,
        success:    bool,
        message:    str,
    ) -> None:
        """Añade una fila a la lista y actualiza la barra de progreso."""
        self._current += 1
        self._actualizar_barra()

        # Fila de resultado
        row = ctk.CTkFrame(self._lista, fg_color=("gray88", "gray22"), corner_radius=6)
        row.pack(fill="x", pady=2, padx=2)

        # Icono
        icono = "✅" if success else "❌"
        ctk.CTkLabel(row, text=icono, width=26).pack(side="left", padx=(8, 0))

        # Nombre del archivo
        ctk.CTkLabel(
            row,
            text=name,
            font=ctk.CTkFont(size=11),
            anchor="w",
        ).pack(side="left", fill="x", expand=True, padx=6)

        # Información de tamaño
        if success and original > 0:
            if original != compressed:
                pct   = ((original - compressed) / original) * 100
                info  = (
                    f"{obtener_tamano_legible(original)} → "
                    f"{obtener_tamano_legible(compressed)}  "
                    f"(-{pct:.0f}%)"
                )
                color = self.COLOR_OK
            else:
                info  = f"{obtener_tamano_legible(original)}  (sin cambio)"
                color = self.COLOR_SIN_CAM
        else:
            info  = message[:50] if message else "Error desconocido"
            color = self.COLOR_ERROR

        ctk.CTkLabel(
            row,
            text=info,
            font=ctk.CTkFont(size=11),
            text_color=color,
        ).pack(side="right", padx=10)

    def show_summary(self, stats: dict) -> None:
        """Muestra el cuadro de resumen una vez terminado el proceso."""
        exitosos   = stats["exitosos"]
        fallidos   = stats["fallidos"]
        total_orig = stats["total_original"]
        total_comp = stats["total_comprimido"]
        carpeta    = stats["carpeta_salida"]

        self._barra.set(1)
        self._lbl_pct.configure(text="100 %")
        self._lbl_estado.configure(
            text=f"¡Completado!  {exitosos} procesadas"
            + (f",  {fallidos} con errores" if fallidos else ""),
            text_color=self.COLOR_OK,
        )

        if total_orig > 0:
            ahorro = total_orig - total_comp
            pct    = (ahorro / total_orig) * 100
            texto  = (
                f"✅  Exitosas: {exitosos}     ❌  Fallidas: {fallidos}\n"
                f"📦  Original:   {obtener_tamano_legible(total_orig)}\n"
                f"📦  Resultado:  {obtener_tamano_legible(total_comp)}\n"
                f"💾  Ahorrado:   {obtener_tamano_legible(ahorro)}  ({pct:.1f}%)\n"
                f"📁  Guardado en: {carpeta}"
            )
        else:
            texto = (
                f"✅  Exitosas: {exitosos}     ❌  Fallidas: {fallidos}\n"
                f"📁  {carpeta}"
            )

        self._lbl_resumen.configure(text=texto)
        self._frame_resumen.pack(fill="x", pady=(10, 0))

    # ── Ayudantes internos ────────────────────────────────────────────────────

    def _actualizar_barra(self) -> None:
        pct = self._current / self._total if self._total else 0
        self._barra.set(pct)
        self._lbl_pct.configure(text=f"{int(pct * 100)} %")
        self._lbl_estado.configure(
            text=f"Procesando…  {self._current} / {self._total}",
        )
