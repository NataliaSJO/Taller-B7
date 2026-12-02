"""Consultas de solo lectura a la tabla fondos_kid de Aurora, mediante la RDS Data API.

La API no escribe nada: lee lo que ha cargado la etapa 4 (database/cargar_extracciones.py).
Todos los valores del usuario viajan como parámetros de la Data API, nunca dentro del SQL;
lo único que se compone son fragmentos fijos elegidos de listas cerradas (filtros y orden).
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

# Aurora se pausa sin uso y tarda unos 15 segundos en despertar (igual que en la etapa 4)
INTENTOS_DESPERTAR = 12
ESPERA_DESPERTAR = 5

# Carpeta de S3 de la que viene el KID (azvalor, cobas, bestinver): markdown/<fuente>/<fecha>/...
FUENTE = "split_part(markdown_origen, '/', 2)"

COLUMNAS = f"""
    nombre_fichero, {FUENTE} AS fuente, isin, nombre_producto, nombre_clase, gestora,
    fecha_documento, fecha_procesamiento, sri, periodo_mantenimiento_anios,
    gastos_corrientes_pct, costes_entrada_pct, costes_salida_pct
"""

# Campos del Anexo A, en su orden: son los que llevan evidencia literal en la extracción
CAMPOS_ANEXO_A = (
    "isin", "nombre_producto", "nombre_clase", "gestora", "fecha_documento", "sri",
    "periodo_mantenimiento_anios", "gastos_corrientes_pct", "costes_entrada_pct", "costes_salida_pct",
)

# Criterios de orden admitidos (lista cerrada: el valor del usuario nunca llega al SQL)
ORDENES = {
    "nombre": "nombre_producto",
    "gestora": "gestora",
    "sri": "sri",
    "gastos": "gastos_corrientes_pct",
    "entrada": "costes_entrada_pct",
    "salida": "costes_salida_pct",
    "mantenimiento": "periodo_mantenimiento_anios",
    "fecha": "fecha_documento",
}


class SinConfiguracion(RuntimeError):
    """Faltan las variables de entorno para conectar con Aurora."""


def configuracion() -> dict[str, str]:
    """Parámetros de conexión de las variables de entorno."""
    cluster = os.environ.get("AURORA_CLUSTER_ARN")
    secreto = os.environ.get("AURORA_SECRET_ARN")
    if not cluster or not secreto:
        raise SinConfiguracion("faltan AURORA_CLUSTER_ARN y AURORA_SECRET_ARN")
    return {
        "cluster_arn": cluster,
        "secret_arn": secreto,
        "database": os.environ.get("AURORA_DATABASE", "fondos"),
        "region": os.environ.get("AWS_REGION", "eu-west-3"),
    }


class BaseDatos:
    """Envoltorio mínimo sobre el cliente rds-data: ejecuta un SELECT y devuelve filas como dict."""

    def __init__(self, config: dict[str, str], rds=None):
        self.config = config
        self.rds = rds or boto3.client(
            "rds-data", region_name=config["region"],
            config=Config(retries={"mode": "standard", "max_attempts": 5}),
        )

    def consultar(self, sql: str, **parametros: Any) -> list[dict[str, Any]]:
        peticion = {
            "resourceArn": self.config["cluster_arn"],
            "secretArn": self.config["secret_arn"],
            "database": self.config["database"],
            "sql": sql,
            "formatRecordsAs": "JSON",
        }
        if parametros:
            peticion["parameters"] = [parametro(nombre, valor) for nombre, valor in parametros.items()]
        respuesta = self._ejecutar(peticion)
        return json.loads(respuesta.get("formattedRecords") or "[]")

    def _ejecutar(self, peticion: dict[str, Any]) -> dict[str, Any]:
        """execute_statement que espera si Aurora está despertando (boto3 no reintenta ese error)."""
        for intento in range(1, INTENTOS_DESPERTAR + 1):
            try:
                return self.rds.execute_statement(**peticion)
            except ClientError as error:
                despertando = error.response.get("Error", {}).get("Code") == "DatabaseResumingException"
                if not despertando or intento == INTENTOS_DESPERTAR:
                    raise
                print(f"Aurora está despertando; reintento en {ESPERA_DESPERTAR} s")
                time.sleep(ESPERA_DESPERTAR)
        raise RuntimeError("inalcanzable")


def parametro(nombre: str, valor: Any) -> dict[str, Any]:
    if isinstance(valor, bool):
        return {"name": nombre, "value": {"booleanValue": valor}}
    if isinstance(valor, int):
        return {"name": nombre, "value": {"longValue": valor}}
    if isinstance(valor, float):
        return {"name": nombre, "value": {"doubleValue": valor}}
    return {"name": nombre, "value": {"stringValue": str(valor)}}


def _patron(texto: str) -> str:
    """Patrón ILIKE de «contiene», con los comodines del usuario escapados."""
    escapado = texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escapado}%"


def listar_fondos(
    bd: BaseDatos,
    *,
    fuente: str | None = None,
    gestora: str | None = None,
    isin: str | None = None,
    buscar: str | None = None,
    sri_min: int | None = None,
    sri_max: int | None = None,
    gastos_max: float | None = None,
    orden: str = "nombre",
    descendente: bool = False,
    limite: int = 100,
    desplazamiento: int = 0,
    incluir_evidencias: bool = False,
) -> dict[str, Any]:
    """Página de KID que cumplen los filtros, con el total para paginar."""
    condiciones: list[str] = []
    parametros: dict[str, Any] = {}
    if fuente:
        condiciones.append(f"{FUENTE} = :fuente")
        parametros["fuente"] = fuente.lower()
    if gestora:
        condiciones.append("gestora ILIKE :gestora ESCAPE '\\'")
        parametros["gestora"] = _patron(gestora)
    if isin:
        condiciones.append("isin = :isin")
        parametros["isin"] = isin.upper()
    if buscar:
        condiciones.append(
            "(nombre_producto ILIKE :buscar ESCAPE '\\' OR nombre_clase ILIKE :buscar ESCAPE '\\' "
            "OR isin ILIKE :buscar ESCAPE '\\')"
        )
        parametros["buscar"] = _patron(buscar)
    if sri_min is not None:
        condiciones.append("sri >= :sri_min")
        parametros["sri_min"] = sri_min
    if sri_max is not None:
        condiciones.append("sri <= :sri_max")
        parametros["sri_max"] = sri_max
    if gastos_max is not None:
        condiciones.append("gastos_corrientes_pct <= :gastos_max")
        parametros["gastos_max"] = float(gastos_max)

    if orden not in ORDENES:
        raise ValueError(f"orden no admitido: {orden}")
    donde = f"WHERE {' AND '.join(condiciones)}" if condiciones else ""
    sentido = "DESC" if descendente else "ASC"

    columnas = COLUMNAS
    if incluir_evidencias:
        columnas += ", modelo, pdf_origen, json_original::text AS json_original"
    sql = f"""
        SELECT {columnas}, count(*) OVER () AS total
        FROM fondos_kid
        {donde}
        ORDER BY {ORDENES[orden]} {sentido} NULLS LAST, nombre_fichero
        LIMIT :limite OFFSET :desplazamiento
    """
    filas = bd.consultar(sql, **parametros, limite=limite, desplazamiento=desplazamiento)
    if filas:
        total = filas[0]["total"]
    elif desplazamiento:
        # Página vacía más allá del final: el total sale de un recuento aparte
        total = bd.consultar(f"SELECT count(*) AS total FROM fondos_kid {donde}", **parametros)[0]["total"]
    else:
        total = 0
    for fila in filas:
        fila.pop("total", None)
        if incluir_evidencias:
            completar_evidencias(fila)
    return {"total": total, "limite": limite, "desplazamiento": desplazamiento, "fondos": filas}


def obtener_fondo(bd: BaseDatos, isin: str) -> dict[str, Any] | None:
    """KID más reciente de un ISIN, con las evidencias literales de cada campo, o None."""
    filas = bd.consultar(
        f"""
        SELECT {COLUMNAS}, modelo, pdf_origen, json_original::text AS json_original
        FROM fondos_kid
        WHERE isin = :isin
        ORDER BY fecha_documento DESC NULLS LAST, fecha_procesamiento DESC NULLS LAST, nombre_fichero
        LIMIT 1
        """,
        isin=isin.upper(),
    )
    if not filas:
        return None
    return completar_evidencias(filas[0])


def completar_evidencias(fondo: dict[str, Any]) -> dict[str, Any]:
    """Adjunta las evidencias del mismo documento, incluso si no tiene ISIN."""
    try:
        original = json.loads(fondo.pop("json_original") or "{}")
    except json.JSONDecodeError:
        original = {}
    fondo["evidencias"] = evidencias(fondo, original)
    return fondo


def evidencias(fondo: dict[str, Any], original: dict[str, Any]) -> list[dict[str, Any]]:
    """Para cada campo del Anexo A: valor cargado, frase literal del KID y si se encontró en el texto.

    `verificada` es None cuando no hay evidencia que comprobar (el campo no aparece en el KID).
    """
    datos = original.get("datos") if isinstance(original.get("datos"), dict) else {}
    verificacion = original.get("verificacion_evidencias")
    verificacion = verificacion if isinstance(verificacion, dict) else {}
    resultado = []
    for campo in CAMPOS_ANEXO_A:
        evidencia = datos.get(f"{campo}_evidencia")
        resultado.append({
            "campo": campo,
            "valor": fondo.get(campo),
            "evidencia": evidencia,
            "verificada": verificacion.get(campo) if evidencia else None,
        })
    return resultado


def resumen_gestoras(bd: BaseDatos) -> list[dict[str, Any]]:
    """Un registro por fuente con recuentos y medias de riesgo y gastos."""
    return bd.consultar(f"""
        SELECT {FUENTE} AS fuente,
               mode() WITHIN GROUP (ORDER BY gestora) AS gestora,
               count(*) AS documentos,
               count(DISTINCT isin) AS isin_distintos,
               round(avg(sri)::numeric, 2)::float8 AS sri_medio,
               round(avg(gastos_corrientes_pct)::numeric, 3)::float8 AS gastos_corrientes_medios_pct,
               max(fecha_documento) AS ultima_fecha_documento,
               max(fecha_procesamiento) AS ultima_descarga
        FROM fondos_kid
        GROUP BY 1
        ORDER BY 1
    """)


def estadisticas(bd: BaseDatos) -> dict[str, Any]:
    """Totales, reparto por SRI y porcentaje de KID en los que se extrajo cada campo del Anexo A."""
    rellenos = ",\n".join(f"count({campo}) AS {campo}" for campo in CAMPOS_ANEXO_A)
    totales = bd.consultar(f"""
        SELECT count(*) AS documentos, count(DISTINCT isin) AS isin_distintos, {rellenos}
        FROM fondos_kid
    """)[0]
    por_sri = bd.consultar("""
        SELECT sri, count(*) AS documentos
        FROM fondos_kid
        GROUP BY sri
        ORDER BY sri NULLS LAST
    """)
    documentos = totales.pop("documentos")
    isin_distintos = totales.pop("isin_distintos")
    completitud = {
        campo: round(100 * totales[campo] / documentos, 1) if documentos else None
        for campo in CAMPOS_ANEXO_A
    }
    return {
        "documentos": documentos,
        "isin_distintos": isin_distintos,
        "por_sri": por_sri,
        "completitud_pct": completitud,
    }
