"""Lectura de la tabla fondos_kid de Aurora para la web, mediante la RDS Data API.

La web no escribe nada: solo lee lo que ha cargado la etapa 4 (database/cargar_extracciones.py).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

# Aurora se pausa sin uso y tarda unos segundos en despertar (igual que en la etapa 4)
INTENTOS_DESPERTAR = 12
ESPERA_DESPERTAR = 5

CONSULTA = """
SELECT nombre_fichero, isin, nombre_producto, nombre_clase, gestora,
       fecha_documento, fecha_procesamiento, sri, periodo_mantenimiento_anios,
       gastos_corrientes_pct, costes_entrada_pct, costes_salida_pct, modelo,
       pdf_origen, json_original::text AS json_original
FROM fondos_kid
ORDER BY gestora, nombre_producto, nombre_clase
"""

# Campos que extrae el LLM, en el orden del Anexo A, con su nombre para mostrar
CAMPOS_KID = {
    "isin": "ISIN",
    "nombre_producto": "Producto",
    "nombre_clase": "Clase",
    "gestora": "Gestora",
    "fecha_documento": "Fecha del documento",
    "sri": "SRI (1-7)",
    "periodo_mantenimiento_anios": "Mantenimiento (años)",
    "gastos_corrientes_pct": "Gastos corrientes (%)",
    "costes_entrada_pct": "Costes de entrada (%)",
    "costes_salida_pct": "Costes de salida (%)",
}

EJEMPLO = Path(__file__).with_name("datos_ejemplo.json")


def configuracion() -> dict[str, str] | None:
    """Parámetros de conexión de las variables de entorno, o None si falta alguno."""
    cluster = os.environ.get("AURORA_CLUSTER_ARN")
    secreto = os.environ.get("AURORA_SECRET_ARN")
    if not cluster or not secreto:
        return None
    return {
        "cluster_arn": cluster,
        "secret_arn": secreto,
        "database": os.environ.get("AURORA_DATABASE", "fondos"),
        "region": os.environ.get("AWS_REGION", "eu-west-3"),
    }


def _ejecutar(rds, **parametros) -> dict[str, Any]:
    """execute_statement que espera si Aurora está despertando (boto3 no reintenta ese error)."""
    for intento in range(1, INTENTOS_DESPERTAR + 1):
        try:
            return rds.execute_statement(**parametros)
        except ClientError as error:
            despertando = error.response.get("Error", {}).get("Code") == "DatabaseResumingException"
            if not despertando or intento == INTENTOS_DESPERTAR:
                raise
            time.sleep(ESPERA_DESPERTAR)
    raise RuntimeError("inalcanzable")


def filas(respuesta: dict[str, Any]) -> list[dict[str, Any]]:
    """Filas de una respuesta con formatRecordsAs=JSON, con json_original ya decodificado."""
    registros = json.loads(respuesta.get("formattedRecords") or "[]")
    for fila in registros:
        original = fila.get("json_original")
        if isinstance(original, str):
            try:
                fila["json_original"] = json.loads(original)
            except json.JSONDecodeError:
                fila["json_original"] = {}
        elif not isinstance(original, dict):
            fila["json_original"] = {}
    return registros


def cargar_fondos(config: dict[str, str], rds=None) -> list[dict[str, Any]]:
    """Todos los KID cargados en Aurora."""
    rds = rds or boto3.client(
        "rds-data", region_name=config["region"],
        config=Config(retries={"mode": "standard", "max_attempts": 5}),
    )
    respuesta = _ejecutar(
        rds,
        resourceArn=config["cluster_arn"],
        secretArn=config["secret_arn"],
        database=config["database"],
        sql=CONSULTA,
        formatRecordsAs="JSON",
    )
    return filas(respuesta)


def cargar_ejemplo() -> list[dict[str, Any]]:
    """Datos inventados para ver la web sin acceso a AWS. Se muestran marcados como ejemplo."""
    return json.loads(EJEMPLO.read_text(encoding="utf-8"))


def evidencias(fondo: dict[str, Any]) -> list[dict[str, Any]]:
    """Para cada campo del Anexo A: valor, frase literal de la que sale y si se encontró en el texto.

    `verificada` es None cuando no hay evidencia que comprobar (el campo no aparece en el KID).
    """
    original = fondo.get("json_original") or {}
    datos = original.get("datos") or {}
    verificacion = original.get("verificacion_evidencias") or {}
    resultado = []
    for campo, etiqueta in CAMPOS_KID.items():
        evidencia = datos.get(f"{campo}_evidencia")
        resultado.append({
            "clave": campo,
            "campo": etiqueta,
            "valor": fondo.get(campo),
            "evidencia": evidencia,
            "verificada": verificacion.get(campo) if evidencia else None,
        })
    return resultado
