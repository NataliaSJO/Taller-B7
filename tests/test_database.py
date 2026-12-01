import json
import sys
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database import cargar_extracciones
from database.cargar_extracciones import (
    DocumentoInvalido,
    _ejecutar,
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


@pytest.mark.parametrize("fecha, esperada", [
    ("2026-01-09", "2026-01-09"),
    ("9120-01-09", None),  # fechas reales de una extracción errónea
    ("3112-12-20", None),
    ("2026-12-02", None),  # posterior a la descarga
    ("2017-12-31", None),
])
def test_fecha_de_documento_imposible(fecha, esperada):
    document = {"markdown_origen": MARKDOWN, "datos": {"fecha_documento": fecha}}
    values, warnings = preparar_documento(document, "extraction/azvalor/20261201/fondo.json")
    assert values["fecha_documento"] == esperada
    assert len(warnings) == (esperada is None)


class AuroraFalsa:
    """Falla con `codigo` las primeras `fallos` llamadas y después responde."""

    def __init__(self, codigo, fallos):
        self.codigo, self.fallos, self.llamadas = codigo, fallos, 0

    def execute_statement(self, **parametros):
        self.llamadas += 1
        if self.llamadas <= self.fallos:
            raise ClientError({"Error": {"Code": self.codigo, "Message": ""}}, "ExecuteStatement")
        return {"records": []}


def test_espera_a_que_aurora_despierte(monkeypatch):
    monkeypatch.setattr(cargar_extracciones.time, "sleep", lambda segundos: None)
    aurora = AuroraFalsa("DatabaseResumingException", fallos=3)
    assert _ejecutar(aurora, sql="SELECT 1") == {"records": []}
    assert aurora.llamadas == 4


def test_no_espera_indefinidamente_ni_reintenta_otros_errores(monkeypatch):
    monkeypatch.setattr(cargar_extracciones.time, "sleep", lambda segundos: None)
    dormida = AuroraFalsa("DatabaseResumingException", fallos=100)
    with pytest.raises(ClientError):
        _ejecutar(dormida, sql="SELECT 1")
    assert dormida.llamadas == cargar_extracciones.INTENTOS_DESPERTAR
    otro = AuroraFalsa("BadRequestException", fallos=100)
    with pytest.raises(ClientError):
        _ejecutar(otro, sql="SELECT 1")
    assert otro.llamadas == 1
