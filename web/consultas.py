"""Cliente HTTP de la API de fondos; la web no accede a Aurora."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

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


def configuracion() -> str | None:
    """URL de la API; solo se permiten ejemplos fuera de Lambda."""
    url = os.environ.get("API_URL", "").strip().rstrip("/")
    if not url and os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        raise ValueError("Falta API_URL en la Lambda web")
    if url and not url.startswith(("http://", "https://")):
        raise ValueError("API_URL debe ser una URL HTTP o HTTPS")
    return url or None


def cargar_fondos(url: str, sesion=None) -> list[dict[str, Any]]:
    """Lee todas las páginas y conserva las evidencias del mismo documento."""
    if sesion is None:
        with requests.Session() as cliente:
            return cargar_fondos(url, cliente)
    fondos = []
    nombres = set()
    total = None
    while True:
        respuesta = sesion.get(
            f"{url.rstrip('/')}/fondos",
            params={"incluir_evidencias": "true", "limite": 500, "desplazamiento": len(fondos)},
            timeout=(5, 75),
        )
        respuesta.raise_for_status()
        pagina = respuesta.json()
        cantidad = pagina.get("total")
        lote = pagina.get("fondos")
        if (type(cantidad) is not int or cantidad < 0 or not isinstance(lote, list)
                or pagina.get("desplazamiento") != len(fondos)
                or (total is not None and cantidad != total)):
            raise ValueError("Paginación inconsistente en la API")
        total = cantidad
        for fondo in lote:
            nombre = fondo["nombre_fichero"]
            if nombre in nombres:
                raise ValueError("Documento duplicado en la API")
            nombres.add(nombre)
        fondos.extend(lote)
        if len(fondos) == total:
            completar_detalles(url, sesion, fondos)
            return fondos
        if not lote or len(fondos) > total:
            raise ValueError("Respuesta incompleta de la API")


def completar_detalles(url: str, sesion, fondos: list[dict[str, Any]]) -> None:
    """Compatibilidad con la API que solo incluye evidencias en /fondos/{isin}."""
    detalles = {}
    for fondo in fondos:
        if isinstance(fondo.get("evidencias"), list):
            continue
        isin = fondo.get("isin")
        if isin and isin not in detalles:
            respuesta = sesion.get(f"{url.rstrip('/')}/fondos/{quote(isin, safe='')}", timeout=(5, 75))
            if respuesta.status_code == 404:
                detalles[isin] = None
            else:
                respuesta.raise_for_status()
                detalles[isin] = respuesta.json()
        detalle = detalles.get(isin)
        # El detalle es el KID más reciente del ISIN: no mezclar versiones distintas.
        if (detalle and detalle.get("nombre_fichero") == fondo["nombre_fichero"]
                and detalle.get("fecha_procesamiento") == fondo.get("fecha_procesamiento")
                and detalle.get("fecha_documento") == fondo.get("fecha_documento")
                and isinstance(detalle.get("evidencias"), list)):
            fondo.update(detalle)
        else:
            fondo["aviso_evidencias"] = "La API no ofrece evidencias para este documento."
            fondo["evidencias"] = [
                dict(campo=campo, valor=fondo.get(campo), evidencia=None, verificada=None)
                for campo in CAMPOS_KID
            ]


def cargar_ejemplo() -> list[dict[str, Any]]:
    """Ejemplos locales, transformados al mismo contrato que la API."""
    fondos = json.loads(EJEMPLO.read_text(encoding="utf-8"))
    for fondo in fondos:
        original = fondo.pop("json_original")
        datos = original.get("datos") or {}
        verificacion = original.get("verificacion_evidencias") or {}
        fondo["evidencias"] = [
            {"campo": campo, "valor": fondo.get(campo),
             "evidencia": datos.get(f"{campo}_evidencia"),
             "verificada": verificacion.get(campo) if datos.get(f"{campo}_evidencia") else None}
            for campo in CAMPOS_KID
        ]
    return fondos


def evidencias(fondo: dict[str, Any]) -> list[dict[str, Any]]:
    """Adapta los identificadores de la API a las etiquetas de la página."""
    return [dict(e, clave=e["campo"], campo=CAMPOS_KID.get(e["campo"], e["campo"]))
            for e in fondo["evidencias"]]
