"""Carga extracciones JSON de S3 en Aurora PostgreSQL mediante RDS Data API.

La CLI carga todo ``extraction/`` por defecto. El handler de Lambda recibe ``claves``
de la etapa de extracción y procesa únicamente esos JSON de la ejecución actual.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

# Aurora se pausa sin uso y tarda unos 15 segundos en despertar
INTENTOS_DESPERTAR = 12
ESPERA_DESPERTAR = 5

# Ningún KID es anterior: el reglamento PRIIPs se aplica desde 2018
FECHA_DOCUMENTO_MINIMA = "2018-01-01"

UPSERT = """
INSERT INTO fondos_kid (
    nombre_fichero, markdown_origen, json_origen, pdf_origen, isin,
    nombre_producto, nombre_clase, gestora, fecha_documento,
    fecha_procesamiento, sri, periodo_mantenimiento_anios,
    gastos_corrientes_pct, costes_entrada_pct, costes_salida_pct, modelo,
    json_original
) VALUES (
    :nombre_fichero, :markdown_origen, :json_origen, :pdf_origen, :isin,
    :nombre_producto, :nombre_clase, :gestora, CAST(:fecha_documento AS date),
    CAST(:fecha_procesamiento AS date), :sri, :periodo_mantenimiento_anios,
    :gastos_corrientes_pct, :costes_entrada_pct, :costes_salida_pct, :modelo,
    CAST(:json_original AS jsonb)
)
ON CONFLICT (nombre_fichero) DO UPDATE SET
    markdown_origen = EXCLUDED.markdown_origen,
    json_origen = EXCLUDED.json_origen,
    pdf_origen = EXCLUDED.pdf_origen,
    isin = EXCLUDED.isin,
    nombre_producto = EXCLUDED.nombre_producto,
    nombre_clase = EXCLUDED.nombre_clase,
    gestora = EXCLUDED.gestora,
    fecha_documento = EXCLUDED.fecha_documento,
    fecha_procesamiento = EXCLUDED.fecha_procesamiento,
    sri = EXCLUDED.sri,
    periodo_mantenimiento_anios = EXCLUDED.periodo_mantenimiento_anios,
    gastos_corrientes_pct = EXCLUDED.gastos_corrientes_pct,
    costes_entrada_pct = EXCLUDED.costes_entrada_pct,
    costes_salida_pct = EXCLUDED.costes_salida_pct,
    modelo = EXCLUDED.modelo,
    json_original = EXCLUDED.json_original,
    cargado_en = now()
WHERE fondos_kid.fecha_procesamiento IS NULL
   OR EXCLUDED.fecha_procesamiento >= fondos_kid.fecha_procesamiento
RETURNING nombre_fichero, (xmax = 0) AS insertado
"""


class DocumentoInvalido(ValueError):
    """El JSON contiene datos que no se pueden cargar de forma segura."""


@dataclass
class Estadisticas:
    encontrados: int = 0
    efectivos: int = 0
    insertados: int = 0
    actualizados: int = 0
    antiguos: int = 0
    fallidos: int = 0
    documentos_con_advertencias: int = 0
    advertencias: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "json_encontrados": self.encontrados,
            "registros_efectivos": self.efectivos,
            "insertados": self.insertados,
            "actualizados": self.actualizados,
            "omitidos_version_antigua": self.antiguos,
            "documentos_fallidos": self.fallidos,
            "documentos_con_advertencias": self.documentos_con_advertencias,
            "advertencias": self.advertencias,
        }


def parameter(name: str, value: Any) -> dict[str, Any]:
    if value is None:
        return {"name": name, "value": {"isNull": True}}
    if isinstance(value, bool):
        return {"name": name, "value": {"booleanValue": value}}
    if isinstance(value, int):
        return {"name": name, "value": {"longValue": value}}
    if isinstance(value, float):
        return {"name": name, "value": {"doubleValue": value}}
    return {"name": name, "value": {"stringValue": str(value)}}


def pdf_key(markdown_key: str) -> str:
    """Convierte markdown/<gestora>/<fecha>/<fichero>.md a download/...pdf."""
    path = PurePosixPath(markdown_key)
    if len(path.parts) < 4 or path.parts[0] != "markdown":
        raise DocumentoInvalido(f"ruta Markdown no válida: {markdown_key}")
    return str(PurePosixPath("download", *path.parts[1:]).with_suffix(".pdf"))


def nombre_fichero(markdown_key: str) -> str:
    path = PurePosixPath(markdown_key)
    if len(path.parts) < 4 or path.parts[0] != "markdown" or path.suffix != ".md":
        raise DocumentoInvalido(f"ruta Markdown no válida: {markdown_key}")
    return path.stem


def fecha_procesamiento(markdown_key: str) -> str:
    raw = PurePosixPath(markdown_key).parts[-2]
    if len(raw) != 8 or not raw.isdigit():
        raise DocumentoInvalido(f"fecha de procesamiento no válida en {markdown_key}")
    try:
        return date.fromisoformat(f"{raw[:4]}-{raw[4:6]}-{raw[6:]}").isoformat()
    except ValueError as error:
        raise DocumentoInvalido(f"fecha de procesamiento no válida en {markdown_key}") from error


def _fecha(value: Any, campo: str, warnings: list[str]) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        warnings.append(f"{campo}: valor no es texto; se convierte a NULL")
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        warnings.append(f"{campo}: fecha ISO inválida {value!r}; se convierte a NULL")
        return None


def _fecha_documento(value: Any, procesado: str, warnings: list[str]) -> str | None:
    """Fecha del KID; si es anterior a 2018 o posterior a su descarga, es un error de extracción."""
    result = _fecha(value, "fecha_documento", warnings)
    if result is not None and not FECHA_DOCUMENTO_MINIMA <= result <= procesado:
        warnings.append(f"fecha_documento: fecha imposible {value!r}; se convierte a NULL")
        return None
    return result


def _numero(value: Any, campo: str, warnings: list[str]) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        warnings.append(f"{campo}: booleano no válido; se convierte a NULL")
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        warnings.append(f"{campo}: número inválido {value!r}; se convierte a NULL")
        return None
    if not math.isfinite(result):
        warnings.append(f"{campo}: número no finito; se convierte a NULL")
        return None
    return result


def _sri(value: Any, warnings: list[str]) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        warnings.append("sri: booleano no válido; se convierte a NULL")
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        warnings.append(f"sri: entero inválido {value!r}; se convierte a NULL")
        return None
    if not math.isfinite(result) or not result.is_integer() or not 1 <= result <= 7:
        warnings.append("sri: debe ser un entero entre 1 y 7; se convierte a NULL")
        return None
    return int(result)


def preparar_documento(document: dict[str, Any], json_key: str) -> tuple[dict[str, Any], list[str]]:
    markdown_key = document.get("markdown_origen")
    if not isinstance(markdown_key, str) or not markdown_key:
        raise DocumentoInvalido("falta markdown_origen")
    datos = document.get("datos")
    if not isinstance(datos, dict):
        raise DocumentoInvalido("falta el objeto datos")

    warnings: list[str] = []
    procesado = fecha_procesamiento(markdown_key)
    values = {
        "nombre_fichero": nombre_fichero(markdown_key),
        "markdown_origen": markdown_key,
        "json_origen": json_key,
        "pdf_origen": pdf_key(markdown_key),
        "isin": datos.get("isin"),
        "nombre_producto": datos.get("nombre_producto"),
        "nombre_clase": datos.get("nombre_clase"),
        "gestora": datos.get("gestora"),
        "fecha_documento": _fecha_documento(datos.get("fecha_documento"), procesado, warnings),
        "fecha_procesamiento": procesado,
        "sri": _sri(datos.get("sri"), warnings),
        "periodo_mantenimiento_anios": _numero(datos.get("periodo_mantenimiento_anios"), "periodo_mantenimiento_anios", warnings),
        "gastos_corrientes_pct": _numero(datos.get("gastos_corrientes_pct"), "gastos_corrientes_pct", warnings),
        "costes_entrada_pct": _numero(datos.get("costes_entrada_pct"), "costes_entrada_pct", warnings),
        "costes_salida_pct": _numero(datos.get("costes_salida_pct"), "costes_salida_pct", warnings),
        "modelo": document.get("modelo"),
        "json_original": json.dumps(document, ensure_ascii=False),
    }
    return values, warnings


def _ejecutar(rds, **parametros) -> dict[str, Any]:
    """execute_statement que espera si Aurora está despertando (boto3 no reintenta ese error)."""
    for intento in range(1, INTENTOS_DESPERTAR + 1):
        try:
            return rds.execute_statement(**parametros)
        except ClientError as error:
            despertando = error.response.get("Error", {}).get("Code") == "DatabaseResumingException"
            if not despertando or intento == INTENTOS_DESPERTAR:
                raise
            print(f"Aurora está despertando; reintento en {ESPERA_DESPERTAR} s")
            time.sleep(ESPERA_DESPERTAR)


def _schema(rds, cluster_arn: str, secret_arn: str, database: str) -> None:
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    for statement in schema.split(";"):
        statement = statement.strip()
        if statement:
            _ejecutar(rds, resourceArn=cluster_arn, secretArn=secret_arn, database=database, sql=statement)


def _load_keys(s3, bucket: str, keys: Iterable[str] | None) -> list[str]:
    if keys is not None:
        flattened: list[str] = []

        def append(value: Any) -> None:
            if isinstance(value, (list, tuple)):
                for nested in value:
                    append(nested)
            elif isinstance(value, str) and value.endswith(".json"):
                flattened.append(value)

        append(list(keys))
        return sorted(flattened)
    paginator = s3.get_paginator("list_objects_v2")
    result: list[str] = []
    for page in paginator.paginate(Bucket=bucket, Prefix="extraction/"):
        result.extend(item["Key"] for item in page.get("Contents", []) if item["Key"].endswith(".json"))
    return sorted(result)


def load(args: argparse.Namespace, *, keys: Iterable[str] | None = None, s3=None, rds=None) -> dict[str, Any]:
    s3 = s3 or boto3.client("s3", region_name=args.region)
    rds = rds or boto3.client("rds-data", region_name=args.region, config=Config(retries={"mode": "standard", "max_attempts": 5}))
    _schema(rds, args.cluster_arn, args.secret_arn, args.database)
    keys = _load_keys(s3, args.bucket, keys)
    stats = Estadisticas(encontrados=len(keys))

    for key in keys:
        try:
            document = json.loads(s3.get_object(Bucket=args.bucket, Key=key)["Body"].read())
            if not isinstance(document, dict):
                raise DocumentoInvalido("el JSON raíz no es un objeto")
            values, warnings = preparar_documento(document, key)
        except (json.JSONDecodeError, DocumentoInvalido, UnicodeDecodeError) as error:
            stats.fallidos += 1
            print(f"FALLIDO {key}: {error}")
            continue

        if warnings:
            stats.documentos_con_advertencias += 1
            stats.advertencias.extend(f"{key}: {warning}" for warning in warnings)
            for warning in warnings:
                print(f"AVISO {key}: {warning}")

        result = _ejecutar(
            rds,
            resourceArn=args.cluster_arn,
            secretArn=args.secret_arn,
            database=args.database,
            sql=UPSERT,
            parameters=[parameter(name, value) for name, value in values.items()],
        )
        records = result.get("records", [])
        if records:
            inserted = records[0][1].get("booleanValue", False)
            stats.efectivos += 1
            if inserted:
                stats.insertados += 1
                print(f"INSERTADO {key}")
            else:
                stats.actualizados += 1
                print(f"ACTUALIZADO {key}")
        else:
            stats.antiguos += 1
            print(f"OMITIDO versión antigua {key}")

    print(json.dumps(stats.as_dict(), ensure_ascii=False, indent=2))
    return stats.as_dict()


def argumentos() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bucket", default=None)
    parser.add_argument("--cluster-arn", default=None)
    parser.add_argument("--secret-arn", default=None)
    parser.add_argument("--database", default="fondos")
    parser.add_argument("--region", default="eu-west-3")
    parser.add_argument("--claves", nargs="+", help="JSON de extraction/ a cargar; sin esta opción, todo el histórico")
    return parser


def main() -> int:
    parser = argumentos()
    args = parser.parse_args()
    args.bucket = args.bucket or os.environ.get("BUCKET_DATOS")
    args.cluster_arn = args.cluster_arn or os.environ.get("AURORA_CLUSTER_ARN")
    args.secret_arn = args.secret_arn or os.environ.get("AURORA_SECRET_ARN")
    missing = [name for name, value in {
        "BUCKET_DATOS": args.bucket,
        "AURORA_CLUSTER_ARN": args.cluster_arn,
        "AURORA_SECRET_ARN": args.secret_arn,
    }.items() if not value]
    if missing:
        parser.error("faltan variables/opciones: " + ", ".join(missing))
    load(args, keys=args.claves)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
