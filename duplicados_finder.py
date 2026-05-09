#!/usr/bin/env python3
"""
Detector y Eliminador de Archivos Duplicados
=============================================
Escanea carpetas recursivamente, detecta archivos duplicados por hash SHA-256
y permite eliminarlos de forma interactiva o automática con confirmación.

Autor: Claude para Alejandro
Sistema: Debian 13 KDE
"""

import os
import sys
import hashlib
import argparse
import json
import shutil
import subprocess
from pathlib import Path
from datetime import datetime
from collections import defaultdict
from typing import Dict, List, Optional, Set, Tuple
from dataclasses import dataclass, field
from enum import Enum

# Intentar importar tqdm para barras de progreso
try:
    from tqdm import tqdm
    TQDM_DISPONIBLE = True
except ImportError:
    TQDM_DISPONIBLE = False

# Intentar importar send2trash para papelera
try:
    from send2trash import send2trash
    TRASH_DISPONIBLE = True
except ImportError:
    TRASH_DISPONIBLE = False


def es_root() -> bool:
    """Verifica si el script se ejecuta como root."""
    return os.geteuid() == 0


def ejecutar_como_sudo(comando: List[str]) -> Tuple[bool, str]:
    """Ejecuta un comando con sudo."""
    try:
        resultado = subprocess.run(
            ['sudo'] + comando,
            capture_output=True,
            text=True
        )
        return resultado.returncode == 0, resultado.stderr
    except Exception as e:
        return False, str(e)


class Colores:
    """Códigos ANSI para colores en terminal."""
    RESET = "\033[0m"
    ROJO = "\033[91m"
    VERDE = "\033[92m"
    AMARILLO = "\033[93m"
    AZUL = "\033[94m"
    MAGENTA = "\033[95m"
    CYAN = "\033[96m"
    NEGRITA = "\033[1m"
    DIM = "\033[2m"


class ModoOperacion(Enum):
    """Modos de operación del script."""
    ANALISIS = "analisis"
    INTERACTIVO = "interactivo"
    AUTOMATICO = "automatico"


class CriterioConservacion(Enum):
    """Criterios para decidir qué archivo conservar."""
    MAS_ANTIGUO = "antiguo"
    MAS_RECIENTE = "reciente"
    RUTA_MAS_CORTA = "ruta_corta"
    RUTA_MAS_LARGA = "ruta_larga"
    MANUAL = "manual"


@dataclass
class InfoArchivo:
    """Información de un archivo."""
    ruta: Path
    tamaño: int
    fecha_modificacion: datetime
    hash_sha256: str = ""

    @property
    def fecha_formateada(self) -> str:
        return self.fecha_modificacion.strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class GrupoDuplicados:
    """Grupo de archivos duplicados."""
    hash_sha256: str
    archivos: List[InfoArchivo] = field(default_factory=list)

    @property
    def tamaño(self) -> int:
        return self.archivos[0].tamaño if self.archivos else 0

    @property
    def cantidad(self) -> int:
        return len(self.archivos)

    @property
    def espacio_recuperable(self) -> int:
        """Espacio que se recuperaría eliminando todos menos uno."""
        return self.tamaño * (self.cantidad - 1)


@dataclass
class Estadisticas:
    """Estadísticas del análisis y eliminación."""
    archivos_analizados: int = 0
    bytes_analizados: int = 0
    grupos_duplicados: int = 0
    archivos_duplicados: int = 0
    archivos_eliminados: int = 0
    bytes_recuperados: int = 0
    errores: List[str] = field(default_factory=list)

    def agregar_error(self, mensaje: str):
        self.errores.append(mensaje)


class DetectorDuplicados:
    """Clase principal para detectar y eliminar archivos duplicados."""

    # Extensiones por categoría
    EXTENSIONES = {
        'imagenes': {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp', '.tiff', '.svg', '.ico', '.raw'},
        'videos': {'.mp4', '.mkv', '.avi', '.mov', '.wmv', '.flv', '.webm', '.m4v', '.mpeg', '.mpg'},
        'audio': {'.mp3', '.wav', '.flac', '.aac', '.ogg', '.wma', '.m4a', '.opus', '.aiff'},
        'documentos': {'.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.odt', '.ods', '.odp', '.txt', '.rtf'},
    }

    def __init__(
        self,
        carpeta_raiz: Path,
        modo: ModoOperacion = ModoOperacion.INTERACTIVO,
        criterio: CriterioConservacion = CriterioConservacion.MAS_ANTIGUO,
        usar_papelera: bool = True,
        usar_sudo: bool = False,
        tamaño_minimo: int = 0,
        extensiones_filtro: Optional[Set[str]] = None,
        carpetas_excluidas: Optional[Set[Path]] = None,
        incluir_ocultos: bool = False,
        profundidad_maxima: Optional[int] = None,
        crear_backup: bool = False,
        carpeta_backup: Optional[Path] = None,
        archivo_log: Optional[Path] = None,
        silencioso: bool = False
    ):
        self.carpeta_raiz = carpeta_raiz.resolve()
        self.modo = modo
        self.criterio = criterio
        self.usar_papelera = usar_papelera and TRASH_DISPONIBLE
        self.usar_sudo = usar_sudo
        self.tamaño_minimo = tamaño_minimo
        self.extensiones_filtro = extensiones_filtro
        self.carpetas_excluidas = carpetas_excluidas or set()
        self.incluir_ocultos = incluir_ocultos
        self.profundidad_maxima = profundidad_maxima
        self.crear_backup = crear_backup
        self.carpeta_backup = carpeta_backup
        self.archivo_log = archivo_log
        self.silencioso = silencioso

        # Estado interno
        self.archivos_por_tamaño: Dict[int, List[InfoArchivo]] = defaultdict(list)
        self.grupos_duplicados: List[GrupoDuplicados] = []
        self.estadisticas = Estadisticas()
        self.log_eliminaciones: List[dict] = []

        # Crear carpeta backup si es necesario
        if self.crear_backup and self.carpeta_backup:
            self.carpeta_backup.mkdir(parents=True, exist_ok=True)

    def _imprimir(self, mensaje: str, color: str = "", fin: str = "\n"):
        """Imprime mensaje con color opcional."""
        if not self.silencioso:
            print(f"{color}{mensaje}{Colores.RESET}", end=fin)

    def _imprimir_encabezado(self, titulo: str):
        """Imprime un encabezado formateado."""
        self._imprimir(f"\n{'='*60}", Colores.CYAN)
        self._imprimir(f" {titulo}", Colores.CYAN + Colores.NEGRITA)
        self._imprimir(f"{'='*60}", Colores.CYAN)

    def _formatear_tamaño(self, bytes_: int) -> str:
        """Formatea bytes a unidad legible."""
        for unidad in ['B', 'KB', 'MB', 'GB', 'TB']:
            if bytes_ < 1024:
                return f"{bytes_:.2f} {unidad}"
            bytes_ /= 1024
        return f"{bytes_:.2f} PB"

    def _calcular_hash(self, ruta: Path, tamaño_bloque: int = 65536) -> str:
        """Calcula hash SHA-256 de un archivo."""
        hasher = hashlib.sha256()
        try:
            with open(ruta, 'rb') as f:
                for bloque in iter(lambda: f.read(tamaño_bloque), b''):
                    hasher.update(bloque)
            return hasher.hexdigest()
        except (IOError, OSError) as e:
            self.estadisticas.agregar_error(f"Error leyendo {ruta}: {e}")
            return ""

    def _debe_procesar(self, ruta: Path, profundidad: int) -> bool:
        """Determina si un archivo/carpeta debe procesarse."""
        # Verificar profundidad
        if self.profundidad_maxima is not None and profundidad > self.profundidad_maxima:
            return False

        # Verificar si es oculto
        if not self.incluir_ocultos and ruta.name.startswith('.'):
            return False

        # Verificar carpetas excluidas
        try:
            for excluida in self.carpetas_excluidas:
                if excluida.resolve() in ruta.resolve().parents or ruta.resolve() == excluida.resolve():
                    return False
        except (OSError, ValueError):
            pass

        return True

    def _archivo_valido(self, ruta: Path) -> bool:
        """Verifica si un archivo cumple los filtros."""
        try:
            # Verificar tamaño mínimo
            tamaño = ruta.stat().st_size
            if tamaño < self.tamaño_minimo:
                return False

            # Verificar extensión
            if self.extensiones_filtro:
                if ruta.suffix.lower() not in self.extensiones_filtro:
                    return False

            return True
        except (OSError, IOError):
            return False

    def _obtener_info_archivo(self, ruta: Path) -> Optional[InfoArchivo]:
        """Obtiene información de un archivo."""
        try:
            stat = ruta.stat()
            return InfoArchivo(
                ruta=ruta,
                tamaño=stat.st_size,
                fecha_modificacion=datetime.fromtimestamp(stat.st_mtime)
            )
        except (OSError, IOError) as e:
            self.estadisticas.agregar_error(f"Error obteniendo info de {ruta}: {e}")
            return None

    def escanear(self) -> int:
        """Escanea la carpeta raíz buscando archivos."""
        self._imprimir_encabezado("FASE 1: Escaneando archivos")
        self._imprimir(f"\nCarpeta raíz: {self.carpeta_raiz}")

        archivos_encontrados = []

        # Recolectar archivos
        for raiz, carpetas, archivos in os.walk(self.carpeta_raiz):
            ruta_raiz = Path(raiz)
            profundidad = len(ruta_raiz.relative_to(self.carpeta_raiz).parts)

            # Filtrar carpetas
            carpetas[:] = [c for c in carpetas if self._debe_procesar(ruta_raiz / c, profundidad + 1)]

            for nombre_archivo in archivos:
                ruta_archivo = ruta_raiz / nombre_archivo

                if not self._debe_procesar(ruta_archivo, profundidad):
                    continue

                if not self._archivo_valido(ruta_archivo):
                    continue

                archivos_encontrados.append(ruta_archivo)

        self._imprimir(f"Archivos encontrados: {len(archivos_encontrados)}")

        # Procesar archivos con barra de progreso
        self._imprimir("\nAgrupando por tamaño...")

        iterador = archivos_encontrados
        if TQDM_DISPONIBLE and not self.silencioso:
            iterador = tqdm(archivos_encontrados, desc="Analizando", unit="archivo")

        for ruta in iterador:
            info = self._obtener_info_archivo(ruta)
            if info:
                self.archivos_por_tamaño[info.tamaño].append(info)
                self.estadisticas.archivos_analizados += 1
                self.estadisticas.bytes_analizados += info.tamaño

        # Contar candidatos (archivos con mismo tamaño)
        candidatos = sum(len(lista) for lista in self.archivos_por_tamaño.values() if len(lista) > 1)
        self._imprimir(f"\nArchivos analizados: {self.estadisticas.archivos_analizados}")
        self._imprimir(f"Datos analizados: {self._formatear_tamaño(self.estadisticas.bytes_analizados)}")
        self._imprimir(f"Candidatos a duplicados (mismo tamaño): {candidatos}")

        return candidatos

    def detectar_duplicados(self) -> int:
        """Detecta duplicados calculando hashes."""
        self._imprimir_encabezado("FASE 2: Detectando duplicados por contenido")

        # Filtrar solo grupos con más de un archivo del mismo tamaño
        grupos_candidatos = {tam: archivos for tam, archivos in self.archivos_por_tamaño.items() if len(archivos) > 1}

        if not grupos_candidatos:
            self._imprimir("\nNo se encontraron candidatos a duplicados.", Colores.VERDE)
            return 0

        total_candidatos = sum(len(archivos) for archivos in grupos_candidatos.values())
        self._imprimir(f"\nCalculando hashes de {total_candidatos} archivos candidatos...")

        archivos_por_hash: Dict[str, List[InfoArchivo]] = defaultdict(list)

        # Crear lista plana para progreso
        todos_candidatos = []
        for archivos in grupos_candidatos.values():
            todos_candidatos.extend(archivos)

        iterador = todos_candidatos
        if TQDM_DISPONIBLE and not self.silencioso:
            iterador = tqdm(todos_candidatos, desc="Calculando hashes", unit="archivo")

        for info in iterador:
            hash_archivo = self._calcular_hash(info.ruta)
            if hash_archivo:
                info.hash_sha256 = hash_archivo
                archivos_por_hash[hash_archivo].append(info)

        # Crear grupos de duplicados
        for hash_val, archivos in archivos_por_hash.items():
            if len(archivos) > 1:
                grupo = GrupoDuplicados(hash_sha256=hash_val, archivos=archivos)
                self.grupos_duplicados.append(grupo)
                self.estadisticas.grupos_duplicados += 1
                self.estadisticas.archivos_duplicados += len(archivos)

        # Ordenar grupos por espacio recuperable (mayor primero)
        self.grupos_duplicados.sort(key=lambda g: g.espacio_recuperable, reverse=True)

        espacio_total_recuperable = sum(g.espacio_recuperable for g in self.grupos_duplicados)

        self._imprimir(f"\nGrupos de duplicados encontrados: {self.estadisticas.grupos_duplicados}", Colores.AMARILLO)
        self._imprimir(f"Archivos duplicados totales: {self.estadisticas.archivos_duplicados}", Colores.AMARILLO)
        self._imprimir(f"Espacio recuperable: {self._formatear_tamaño(espacio_total_recuperable)}", Colores.VERDE + Colores.NEGRITA)

        return self.estadisticas.grupos_duplicados

    def _seleccionar_conservar(self, grupo: GrupoDuplicados) -> InfoArchivo:
        """Selecciona qué archivo conservar según el criterio."""
        archivos = grupo.archivos

        if self.criterio == CriterioConservacion.MAS_ANTIGUO:
            return min(archivos, key=lambda a: a.fecha_modificacion)
        elif self.criterio == CriterioConservacion.MAS_RECIENTE:
            return max(archivos, key=lambda a: a.fecha_modificacion)
        elif self.criterio == CriterioConservacion.RUTA_MAS_CORTA:
            return min(archivos, key=lambda a: len(str(a.ruta)))
        elif self.criterio == CriterioConservacion.RUTA_MAS_LARGA:
            return max(archivos, key=lambda a: len(str(a.ruta)))
        else:
            return archivos[0]

    def _mostrar_grupo(self, grupo: GrupoDuplicados, numero: int, conservar: InfoArchivo):
        """Muestra información de un grupo de duplicados."""
        self._imprimir(f"\n{'─'*60}", Colores.DIM)
        self._imprimir(f"Grupo {numero} | {grupo.cantidad} archivos | {self._formatear_tamaño(grupo.tamaño)} c/u", Colores.NEGRITA)
        self._imprimir(f"Espacio recuperable: {self._formatear_tamaño(grupo.espacio_recuperable)}", Colores.VERDE)
        self._imprimir(f"Hash: {grupo.hash_sha256[:16]}...", Colores.DIM)

        for i, archivo in enumerate(grupo.archivos, 1):
            es_conservar = archivo == conservar
            marcador = "✓ CONSERVAR" if es_conservar else "✗ Eliminar"
            color = Colores.VERDE if es_conservar else Colores.ROJO

            self._imprimir(f"\n  [{i}] {marcador}", color + Colores.NEGRITA)
            self._imprimir(f"      Ruta: {archivo.ruta}", color)
            self._imprimir(f"      Fecha: {archivo.fecha_formateada}", Colores.DIM)

    def _eliminar_archivo(self, archivo: InfoArchivo) -> bool:
        """Elimina un archivo (a papelera o permanentemente, con sudo si es necesario)."""
        try:
            # Backup si está habilitado
            if self.crear_backup and self.carpeta_backup:
                destino_backup = self.carpeta_backup / archivo.ruta.name
                # Evitar sobrescribir
                contador = 1
                while destino_backup.exists():
                    destino_backup = self.carpeta_backup / f"{archivo.ruta.stem}_{contador}{archivo.ruta.suffix}"
                    contador += 1

                # Copiar con sudo si es necesario
                if self.usar_sudo:
                    exito, error = ejecutar_como_sudo(['cp', '-p', str(archivo.ruta), str(destino_backup)])
                    if not exito:
                        self.estadisticas.agregar_error(f"Error en backup de {archivo.ruta}: {error}")
                else:
                    shutil.copy2(archivo.ruta, destino_backup)

            # Eliminar
            eliminado = False
            metodo = ''

            # Intentar primero sin sudo (si no se forzó sudo)
            if not self.usar_sudo:
                try:
                    if self.usar_papelera:
                        send2trash(str(archivo.ruta))
                        eliminado = True
                        metodo = 'papelera'
                    else:
                        archivo.ruta.unlink()
                        eliminado = True
                        metodo = 'permanente'
                except PermissionError:
                    # Si falla por permisos, intentar con sudo
                    self._imprimir(f"    ⚠ Sin permisos, intentando con sudo...", Colores.AMARILLO)
                    pass
                except Exception as e:
                    # Otros errores, intentar con sudo si es posible
                    if "Permission denied" in str(e) or "Operation not permitted" in str(e):
                        pass
                    else:
                        raise

            # Si no se eliminó y se permite sudo, intentar con sudo
            if not eliminado:
                exito, error = ejecutar_como_sudo(['rm', '-f', str(archivo.ruta)])
                if exito:
                    eliminado = True
                    metodo = 'sudo'
                else:
                    self.estadisticas.agregar_error(f"Error eliminando {archivo.ruta} con sudo: {error}")
                    return False

            if eliminado:
                # Registrar en log
                self.log_eliminaciones.append({
                    'ruta': str(archivo.ruta),
                    'tamaño': archivo.tamaño,
                    'hash': archivo.hash_sha256,
                    'fecha_eliminacion': datetime.now().isoformat(),
                    'metodo': metodo
                })
                return True

            return False

        except Exception as e:
            self.estadisticas.agregar_error(f"Error eliminando {archivo.ruta}: {e}")
            return False

    def _procesar_interactivo(self):
        """Procesa duplicados en modo interactivo."""
        self._imprimir_encabezado("FASE 3: Procesamiento interactivo")

        self._imprimir("\nOpciones disponibles:")
        self._imprimir("  [S] Sí, eliminar duplicados de este grupo")
        self._imprimir("  [N] No, saltar este grupo")
        self._imprimir("  [M] Selección manual (elegir cuál conservar)")
        self._imprimir("  [T] Eliminar todos los duplicados restantes")
        self._imprimir("  [Q] Salir sin más cambios")

        eliminar_todos = False

        for i, grupo in enumerate(self.grupos_duplicados, 1):
            conservar = self._seleccionar_conservar(grupo)
            self._mostrar_grupo(grupo, i, conservar)

            if eliminar_todos:
                respuesta = 's'
            else:
                self._imprimir(f"\n¿Eliminar {grupo.cantidad - 1} duplicado(s)? [S/n/m/t/q]: ", Colores.AMARILLO, fin="")
                respuesta = input().strip().lower() or 's'

            if respuesta == 'q':
                self._imprimir("\nSaliendo sin más cambios...", Colores.AMARILLO)
                break
            elif respuesta == 't':
                eliminar_todos = True
                respuesta = 's'
            elif respuesta == 'm':
                # Selección manual
                self._imprimir("\nIngresa el número del archivo a CONSERVAR: ", Colores.CYAN, fin="")
                try:
                    seleccion = int(input().strip())
                    if 1 <= seleccion <= len(grupo.archivos):
                        conservar = grupo.archivos[seleccion - 1]
                        respuesta = 's'
                    else:
                        self._imprimir("Selección inválida, saltando grupo.", Colores.ROJO)
                        continue
                except ValueError:
                    self._imprimir("Entrada inválida, saltando grupo.", Colores.ROJO)
                    continue

            if respuesta == 's':
                eliminados_grupo = 0
                for archivo in grupo.archivos:
                    if archivo != conservar:
                        if self._eliminar_archivo(archivo):
                            eliminados_grupo += 1
                            self.estadisticas.archivos_eliminados += 1
                            self.estadisticas.bytes_recuperados += archivo.tamaño

                if eliminados_grupo > 0:
                    self._imprimir(f"  ✓ {eliminados_grupo} archivo(s) eliminado(s)", Colores.VERDE)
            else:
                self._imprimir("  → Grupo omitido", Colores.DIM)

    def _procesar_automatico(self):
        """Procesa duplicados en modo automático con confirmación final."""
        self._imprimir_encabezado("FASE 3: Procesamiento automático")

        criterio_texto = {
            CriterioConservacion.MAS_ANTIGUO: "más antiguo",
            CriterioConservacion.MAS_RECIENTE: "más reciente",
            CriterioConservacion.RUTA_MAS_CORTA: "ruta más corta",
            CriterioConservacion.RUTA_MAS_LARGA: "ruta más larga",
        }

        self._imprimir(f"\nCriterio de conservación: {criterio_texto.get(self.criterio, 'manual')}")

        # Mostrar resumen de lo que se hará
        total_a_eliminar = sum(g.cantidad - 1 for g in self.grupos_duplicados)
        espacio_a_recuperar = sum(g.espacio_recuperable for g in self.grupos_duplicados)

        self._imprimir(f"\nSe eliminarán {total_a_eliminar} archivos duplicados")
        self._imprimir(f"Espacio a recuperar: {self._formatear_tamaño(espacio_a_recuperar)}")

        # Mostrar primeros grupos como muestra
        self._imprimir("\nPrimeros 5 grupos (muestra):")
        for i, grupo in enumerate(self.grupos_duplicados[:5], 1):
            conservar = self._seleccionar_conservar(grupo)
            self._imprimir(f"\n  Grupo {i}: {grupo.cantidad} archivos de {self._formatear_tamaño(grupo.tamaño)}")
            self._imprimir(f"    Conservar: {conservar.ruta.name}", Colores.VERDE)

        if len(self.grupos_duplicados) > 5:
            self._imprimir(f"\n  ... y {len(self.grupos_duplicados) - 5} grupos más")

        # Confirmación final
        self._imprimir(f"\n¿Proceder con la eliminación? [s/N]: ", Colores.AMARILLO + Colores.NEGRITA, fin="")
        respuesta = input().strip().lower()

        if respuesta != 's':
            self._imprimir("\nOperación cancelada.", Colores.AMARILLO)
            return

        # Procesar
        self._imprimir("\nEliminando duplicados...")

        iterador = self.grupos_duplicados
        if TQDM_DISPONIBLE and not self.silencioso:
            iterador = tqdm(self.grupos_duplicados, desc="Eliminando", unit="grupo")

        for grupo in iterador:
            conservar = self._seleccionar_conservar(grupo)
            for archivo in grupo.archivos:
                if archivo != conservar:
                    if self._eliminar_archivo(archivo):
                        self.estadisticas.archivos_eliminados += 1
                        self.estadisticas.bytes_recuperados += archivo.tamaño

    def _procesar_analisis(self):
        """Modo solo análisis, muestra duplicados sin eliminar."""
        self._imprimir_encabezado("FASE 3: Reporte de análisis (solo lectura)")

        for i, grupo in enumerate(self.grupos_duplicados, 1):
            conservar = self._seleccionar_conservar(grupo)
            self._mostrar_grupo(grupo, i, conservar)

        self._imprimir(f"\n{'─'*60}", Colores.DIM)
        self._imprimir("\nModo análisis: No se eliminó ningún archivo.", Colores.CYAN)

    def procesar(self):
        """Procesa los duplicados según el modo configurado."""
        if not self.grupos_duplicados:
            self._imprimir("\nNo hay duplicados para procesar.", Colores.VERDE)
            return

        if self.modo == ModoOperacion.ANALISIS:
            self._procesar_analisis()
        elif self.modo == ModoOperacion.INTERACTIVO:
            self._procesar_interactivo()
        elif self.modo == ModoOperacion.AUTOMATICO:
            self._procesar_automatico()

    def mostrar_resumen(self):
        """Muestra resumen final de la operación."""
        self._imprimir_encabezado("RESUMEN FINAL")

        self._imprimir(f"\nArchivos analizados: {self.estadisticas.archivos_analizados}")
        self._imprimir(f"Datos analizados: {self._formatear_tamaño(self.estadisticas.bytes_analizados)}")
        self._imprimir(f"Grupos de duplicados: {self.estadisticas.grupos_duplicados}")
        self._imprimir(f"Archivos duplicados encontrados: {self.estadisticas.archivos_duplicados}")

        if self.modo != ModoOperacion.ANALISIS:
            self._imprimir(f"\nArchivos eliminados: {self.estadisticas.archivos_eliminados}", Colores.VERDE if self.estadisticas.archivos_eliminados > 0 else "")
            self._imprimir(f"Espacio recuperado: {self._formatear_tamaño(self.estadisticas.bytes_recuperados)}", Colores.VERDE + Colores.NEGRITA if self.estadisticas.bytes_recuperados > 0 else "")

        if self.estadisticas.errores:
            self._imprimir(f"\nErrores encontrados: {len(self.estadisticas.errores)}", Colores.ROJO)
            for error in self.estadisticas.errores[:5]:
                self._imprimir(f"  • {error}", Colores.DIM)
            if len(self.estadisticas.errores) > 5:
                self._imprimir(f"  ... y {len(self.estadisticas.errores) - 5} errores más", Colores.DIM)

        # Guardar log si está configurado
        if self.archivo_log and self.log_eliminaciones:
            self._guardar_log()

    def _guardar_log(self):
        """Guarda el log de eliminaciones a archivo."""
        try:
            log_data = {
                'fecha_ejecucion': datetime.now().isoformat(),
                'carpeta_raiz': str(self.carpeta_raiz),
                'modo': self.modo.value,
                'criterio': self.criterio.value,
                'estadisticas': {
                    'archivos_analizados': self.estadisticas.archivos_analizados,
                    'grupos_duplicados': self.estadisticas.grupos_duplicados,
                    'archivos_eliminados': self.estadisticas.archivos_eliminados,
                    'bytes_recuperados': self.estadisticas.bytes_recuperados,
                },
                'eliminaciones': self.log_eliminaciones
            }

            with open(self.archivo_log, 'w', encoding='utf-8') as f:
                json.dump(log_data, f, indent=2, ensure_ascii=False)

            self._imprimir(f"\nLog guardado en: {self.archivo_log}", Colores.CYAN)
        except Exception as e:
            self.estadisticas.agregar_error(f"Error guardando log: {e}")

    def ejecutar(self):
        """Ejecuta el proceso completo."""
        self._imprimir(f"\n{Colores.CYAN}{Colores.NEGRITA}╔══════════════════════════════════════════════════════════╗{Colores.RESET}")
        self._imprimir(f"{Colores.CYAN}{Colores.NEGRITA}║     DETECTOR Y ELIMINADOR DE ARCHIVOS DUPLICADOS        ║{Colores.RESET}")
        self._imprimir(f"{Colores.CYAN}{Colores.NEGRITA}╚══════════════════════════════════════════════════════════╝{Colores.RESET}")

        # Verificar dependencias opcionales
        if not TQDM_DISPONIBLE:
            self._imprimir("\n⚠ tqdm no instalado. Sin barras de progreso.", Colores.AMARILLO)
            self._imprimir("  Instalar con: pip install tqdm --break-system-packages", Colores.DIM)

        if not TRASH_DISPONIBLE and self.usar_papelera:
            self._imprimir("\n⚠ send2trash no instalado. Se eliminará permanentemente.", Colores.AMARILLO)
            self._imprimir("  Instalar con: pip install send2trash --break-system-packages", Colores.DIM)
            self.usar_papelera = False

        # Mostrar configuración
        self._imprimir(f"\nModo: {self.modo.value}")
        self._imprimir(f"Criterio: {self.criterio.value}")
        self._imprimir(f"Papelera: {'Sí' if self.usar_papelera else 'No (eliminación permanente)'}")
        self._imprimir(f"Usar sudo: {'Sí (forzado)' if self.usar_sudo else 'Auto (si es necesario)'}")
        if self.tamaño_minimo > 0:
            self._imprimir(f"Tamaño mínimo: {self._formatear_tamaño(self.tamaño_minimo)}")
        if self.extensiones_filtro:
            self._imprimir(f"Extensiones: {', '.join(self.extensiones_filtro)}")
        if self.carpetas_excluidas:
            self._imprimir(f"Carpetas excluidas: {len(self.carpetas_excluidas)}")

        # Ejecutar fases
        self.escanear()
        if self.detectar_duplicados() > 0:
            self.procesar()
        self.mostrar_resumen()


def obtener_extensiones_categoria(categorias: List[str]) -> Set[str]:
    """Obtiene extensiones de las categorías especificadas."""
    extensiones = set()
    for cat in categorias:
        cat_lower = cat.lower()
        if cat_lower in DetectorDuplicados.EXTENSIONES:
            extensiones.update(DetectorDuplicados.EXTENSIONES[cat_lower])
    return extensiones


def main():
    parser = argparse.ArgumentParser(
        description="Detector y eliminador de archivos duplicados",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ejemplos de uso:
  %(prog)s ~/Descargas                          # Modo interactivo en Descargas
  %(prog)s ~/Fotos --modo analisis              # Solo analizar, sin eliminar
  %(prog)s ~/Documentos --modo automatico       # Automático con confirmación final
  %(prog)s ~/Videos --tipo videos --min 100M    # Solo videos mayores a 100MB
  %(prog)s ~/Música --criterio reciente         # Conservar el más reciente
  %(prog)s . --excluir .git node_modules        # Excluir carpetas
  %(prog)s /media/disco --sudo --permanente     # Disco externo con sudo
        """
    )

    parser.add_argument(
        "carpeta",
        type=Path,
        help="Carpeta raíz a escanear"
    )

    parser.add_argument(
        "-m", "--modo",
        choices=["analisis", "interactivo", "automatico"],
        default="interactivo",
        help="Modo de operación (default: interactivo)"
    )

    parser.add_argument(
        "-c", "--criterio",
        choices=["antiguo", "reciente", "ruta_corta", "ruta_larga"],
        default="antiguo",
        help="Criterio para elegir qué conservar (default: antiguo)"
    )

    parser.add_argument(
        "--permanente",
        action="store_true",
        help="Eliminar permanentemente (no usar papelera)"
    )

    parser.add_argument(
        "--sudo",
        action="store_true",
        help="Usar sudo para eliminar (útil para dispositivos externos)"
    )

    parser.add_argument(
        "--min",
        type=str,
        default="0",
        help="Tamaño mínimo de archivo (ej: 1M, 500K, 1G)"
    )

    parser.add_argument(
        "-t", "--tipo",
        nargs="+",
        choices=["imagenes", "videos", "audio", "documentos"],
        help="Filtrar por tipo de archivo"
    )

    parser.add_argument(
        "-e", "--extension",
        nargs="+",
        help="Filtrar por extensiones específicas (ej: .jpg .png)"
    )

    parser.add_argument(
        "--excluir",
        nargs="+",
        type=Path,
        help="Carpetas a excluir del escaneo"
    )

    parser.add_argument(
        "--ocultos",
        action="store_true",
        help="Incluir archivos y carpetas ocultos"
    )

    parser.add_argument(
        "--profundidad",
        type=int,
        help="Profundidad máxima de escaneo"
    )

    parser.add_argument(
        "--backup",
        type=Path,
        help="Carpeta para guardar backup antes de eliminar"
    )

    parser.add_argument(
        "--log",
        type=Path,
        help="Archivo para guardar log de eliminaciones (JSON)"
    )

    parser.add_argument(
        "-q", "--silencioso",
        action="store_true",
        help="Modo silencioso (menos output)"
    )

    args = parser.parse_args()

    # Verificar carpeta existe
    if not args.carpeta.exists():
        print(f"Error: La carpeta '{args.carpeta}' no existe.", file=sys.stderr)
        sys.exit(1)

    if not args.carpeta.is_dir():
        print(f"Error: '{args.carpeta}' no es una carpeta.", file=sys.stderr)
        sys.exit(1)

    # Parsear tamaño mínimo
    tamaño_min = 0
    if args.min != "0":
        try:
            valor = args.min.upper()
            if valor.endswith('K'):
                tamaño_min = int(float(valor[:-1]) * 1024)
            elif valor.endswith('M'):
                tamaño_min = int(float(valor[:-1]) * 1024 * 1024)
            elif valor.endswith('G'):
                tamaño_min = int(float(valor[:-1]) * 1024 * 1024 * 1024)
            else:
                tamaño_min = int(valor)
        except ValueError:
            print(f"Error: Tamaño mínimo inválido: {args.min}", file=sys.stderr)
            sys.exit(1)

    # Obtener extensiones
    extensiones = None
    if args.tipo:
        extensiones = obtener_extensiones_categoria(args.tipo)
    if args.extension:
        if extensiones is None:
            extensiones = set()
        for ext in args.extension:
            extensiones.add(ext if ext.startswith('.') else f'.{ext}')

    # Convertir carpetas excluidas a rutas absolutas
    carpetas_excluidas = None
    if args.excluir:
        carpetas_excluidas = {Path(c).resolve() for c in args.excluir}

    # Mapear modo y criterio
    modo_map = {
        "analisis": ModoOperacion.ANALISIS,
        "interactivo": ModoOperacion.INTERACTIVO,
        "automatico": ModoOperacion.AUTOMATICO
    }

    criterio_map = {
        "antiguo": CriterioConservacion.MAS_ANTIGUO,
        "reciente": CriterioConservacion.MAS_RECIENTE,
        "ruta_corta": CriterioConservacion.RUTA_MAS_CORTA,
        "ruta_larga": CriterioConservacion.RUTA_MAS_LARGA
    }

    # Crear y ejecutar detector
    detector = DetectorDuplicados(
        carpeta_raiz=args.carpeta,
        modo=modo_map[args.modo],
        criterio=criterio_map[args.criterio],
        usar_papelera=not args.permanente,
        usar_sudo=args.sudo,
        tamaño_minimo=tamaño_min,
        extensiones_filtro=extensiones,
        carpetas_excluidas=carpetas_excluidas,
        incluir_ocultos=args.ocultos,
        profundidad_maxima=args.profundidad,
        crear_backup=args.backup is not None,
        carpeta_backup=args.backup,
        archivo_log=args.log,
        silencioso=args.silencioso
    )

    try:
        detector.ejecutar()
    except KeyboardInterrupt:
        print("\n\nOperación cancelada por el usuario.")
        sys.exit(130)


if __name__ == "__main__":
    main()
