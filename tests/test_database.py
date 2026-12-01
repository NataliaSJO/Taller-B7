import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database.cargar_extracciones import (
    DocumentoInvalido,
    fecha_procesamiento,
    nombre_fichero,
    pdf_key,
    preparar_documento,
)


MARKDOWN = "markdown/azvalor/20261201/azvalor-iberia-fi_datos_fundamentales.md"


def test_identificadores_y_trazabilidad():
    assert nombre_fichero(MARKDOWN) == "azvalor-iberia-fi_datos_fundamentales"
    assert pdf_key(MARKDOWN) == "download/azvalor/20261201/azvalor-iberia-fi_datos_fundamentales.pdf"
    assert fecha_procesamiento(MARKDOWN) == "2026-12-01"


def test_fecha_de_procesamiento_invalida():
    with pytest.raises(DocumentoInvalido):
        fecha_procesamiento("markdown/azvalor/20261301/fondo.md")


def test_validacion_conserva_json_y_anula_datos_invalidos():
    document = {
        "markdown_origen": MARKDOWN,
        "modelo": "mistral.ministral-3-8b-instruct",
        "datos": {
            "isin": None,
            "fecha_documento": "no-es-fecha",
            "sri": 9,
            "gastos_corrientes_pct": "NaN",
        },
        "verificacion_evidencias": {"sri": False},
    }
    values, warnings = preparar_documento(document, "extraction/azvalor/20261201/fondo.json")
    assert values["nombre_fichero"] == "azvalor-iberia-fi_datos_fundamentales"
    assert values["fecha_documento"] is None
    assert values["sri"] is None
    assert values["gastos_corrientes_pct"] is None
    assert json.loads(values["json_original"]) == document
    assert len(warnings) == 3
