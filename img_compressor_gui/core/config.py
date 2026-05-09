"""Constantes globales de la aplicación."""

FORMATOS_SOPORTADOS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".tif"}

NIVELES_CALIDAD = {
    "maxima": {
        "etiqueta":    "Máxima  (95%)",
        "descripcion": "Sin pérdida visible — ideal para archivos de trabajo",
        "jpeg_quality": 95,
        "webp_quality": 95,
        "png_compress":  1,
    },
    "alta": {
        "etiqueta":    "Alta    (85%)",
        "descripcion": "Muy buena calidad — apta para fotografías",
        "jpeg_quality": 85,
        "webp_quality": 85,
        "png_compress":  6,
    },
    "media": {
        "etiqueta":    "Media   (75%)",
        "descripcion": "Balance calidad/tamaño — opción recomendada",
        "jpeg_quality": 75,
        "webp_quality": 75,
        "png_compress":  7,
    },
    "baja": {
        "etiqueta":    "Baja    (60%)",
        "descripcion": "Máxima compresión — ideal para uso web",
        "jpeg_quality": 60,
        "webp_quality": 60,
        "png_compress":  9,
    },
}

PARALELO_MIN     = 1
PARALELO_MAX     = 16
PARALELO_DEFAULT = 4
