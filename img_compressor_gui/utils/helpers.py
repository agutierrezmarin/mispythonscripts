"""Funciones auxiliares reutilizables."""


def obtener_tamano_legible(bytes_size: int) -> str:
    """Convierte bytes en una cadena legible (B, KB, MB, GB)."""
    for unit in ("B", "KB", "MB", "GB"):
        if bytes_size < 1024:
            return f"{bytes_size:.1f} {unit}"
        bytes_size /= 1024
    return f"{bytes_size:.1f} TB"
