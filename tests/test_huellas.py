"""Reutilización de resultados por huellas (SHA-256 del origen y versión del código), sin AWS."""

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
# Las pruebas no llaman al modelo: basta con un sustituto de la librería
sys.modules.setdefault("langchain_aws", SimpleNamespace(ChatBedrockConverse=None))

from common import almacenamiento_s3 as alm
from database.cargar_extracciones import preparar_documento
from pdf_markdown import pdf_a_markdown as conversion
from structured_output import extractor_kid as extraccion

BUCKET = "bucket"
PDF = "download/azvalor/20261201/fondo_datos_fundamentales.pdf"
MD = "markdown/azvalor/20261201/fondo_datos_fundamentales.md"
JSON = "extraction/azvalor/20261201/fondo_datos_fundamentales.json"


class S3Falso:
    """Lo justo de S3 para las etapas: objetos con contenido y metadatos."""

    def __init__(self):
        self.objetos = {}

    def put_object(self, Bucket, Key, Body, ContentType, Metadata):
        self.objetos[Key] = (Body, dict(Metadata))

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.objetos[Key][0])}

    def head_object(self, Bucket, Key):
        if Key not in self.objetos:
            raise ClientError({"Error": {"Code": "404", "Message": ""}}, "HeadObject")
        return {"Metadata": self.objetos[Key][1]}

    def subir_pdf(self, contenido, con_huella=True):
        meta = {"sha256": alm.sha256(contenido)} if con_huella else {}
        self.put_object(BUCKET, PDF, contenido, "application/pdf", meta)


@pytest.fixture
def s3(monkeypatch):
    s3 = S3Falso()
    monkeypatch.setattr(alm, "conectar", lambda bucket: s3)
    monkeypatch.setattr(
        alm, "listar_claves",
        lambda s3_, bucket, carpeta, ext: sorted(k for k in s3.objetos if k.startswith(carpeta + "/") and k.endswith(ext)),
    )
    return s3


def test_huella_igual_en_windows_y_linux(tmp_path):
    windows, linux = tmp_path / "a" / "codigo.py", tmp_path / "b" / "codigo.py"
    for fichero, texto in ((windows, b"x = 1\r\ny = 2\r\n"), (linux, b"x = 1\ny = 2\n")):
        fichero.parent.mkdir()
        fichero.write_bytes(texto)
    assert alm.huella_codigo([windows]) == alm.huella_codigo([linux])
    assert alm.huella_codigo([windows]) != alm.huella_codigo([windows], "otra opción")
    linux.write_bytes(b"x = 1\ny = 3\n")
    assert alm.huella_codigo([windows]) != alm.huella_codigo([linux])


def test_conversion_solo_regenera_lo_que_cambia(s3, monkeypatch):
    llamadas = []
    monkeypatch.setattr(conversion, "pdf_a_markdown", lambda contenido, ocr, idioma: llamadas.append(contenido) or "# KID")

    def convertir(**opciones):
        return conversion.convertir_pdfs(BUCKET, "azvalor", "20261201", **opciones)

    s3.subir_pdf(b"PDF v1")
    s3.put_object(BUCKET, MD, b"# antiguo", "text/markdown", {"pdf-origen": PDF})  # .md de antes, sin huellas
    assert convertir()["convertidos"] == [MD]
    resumen = convertir()
    assert (resumen["omitidos"], resumen["claves"]) == ([MD], [MD])  # al día: la etapa 3 lo sigue recibiendo
    s3.subir_pdf(b"PDF v2")  # la gestora publica un KID nuevo
    assert convertir()["convertidos"] == [MD]
    monkeypatch.setattr(conversion, "VERSION_CONVERSION", "codigo-nuevo")
    assert convertir()["convertidos"] == [MD]
    assert convertir(modo_ocr="siempre")["convertidos"] == [MD]  # otras opciones, otro resultado
    assert convertir(modo_ocr="siempre")["omitidos"] == [MD]
    assert convertir(modo_ocr="siempre", sobrescribir=True)["convertidos"] == [MD]
    s3.subir_pdf(b"PDF v2", con_huella=False)  # PDF subido a mano: sin huella no se puede comparar
    assert convertir(modo_ocr="siempre")["convertidos"] == [MD]
    assert len(llamadas) == 6


class ModeloFalso:
    def __init__(self, llamadas):
        self.llamadas = llamadas

    def with_structured_output(self, esquema, method):
        return self

    def invoke(self, prompt):
        self.llamadas.append(prompt)
        return extraccion.DatosKID(isin="ES0112616000", sri=4, gastos_corrientes_pct=1.91, fecha_documento="2026-01-09")


def test_extraccion_no_repite_llamadas_y_el_json_entra_en_aurora(s3, monkeypatch):
    llamadas = []
    monkeypatch.setattr(extraccion, "ChatBedrockConverse", lambda **opciones: ModeloFalso(llamadas))

    def extraer(**opciones):
        return extraccion.extraer_kids(BUCKET, "azvalor", "20261201", claves=[MD], **opciones)

    s3.put_object(BUCKET, MD, b"ISIN ES0112616000", "text/markdown", {})
    assert extraer()["extraidos"] == [JSON]
    resumen = extraer()
    assert (resumen["omitidos"], resumen["claves"], len(llamadas)) == ([JSON], [JSON], 1)
    s3.put_object(BUCKET, MD, b"ISIN ES0112616000 corregido", "text/markdown", {})
    assert extraer()["extraidos"] == [JSON]
    monkeypatch.setattr(extraccion, "MODELO", "otro.modelo")
    assert extraer()["extraidos"] == [JSON]
    monkeypatch.setattr(extraccion, "VERSION_EXTRACCION", "prompt-nuevo")
    assert extraer()["extraidos"] == [JSON]
    assert extraer(sobrescribir=True)["extraidos"] == [JSON]
    assert len(llamadas) == 5

    # El JSON conserva el formato que carga la etapa 4 (Aurora)
    documento = json.loads(s3.objetos[JSON][0])
    valores, avisos = preparar_documento(documento, JSON)
    assert (valores["isin"], valores["sri"], valores["fecha_documento"], avisos) == ("ES0112616000", 4, "2026-01-09", [])
    assert valores["modelo"] == "otro.modelo"


@pytest.mark.parametrize("evidencia, esperado", [
    ("Comisiones de gestión y otros costes administrativos o de funcionamiento | 1,8 % del valor", True),
    ("Costes de entrada: No cobramos comisión de entrada.", True),
    ("Comisiones de gestión y otros costes administrativos o de funcionamiento | 18 % del valor", False),
    ("Costes de entrada: 2 %", False),
])
def test_evidencias_toleran_la_marca_de_las_tablas(evidencia, esperado):
    texto = (
        "|**Comisiones de gestión y otros**<br>**costes administrativos o de**<br>**funcionamiento**"
        "|1,8 % del valor de su inversión al año.|184 €|\n|**Costes de entrada**|No cobramos comisión de entrada.|0 €|"
    )
    datos = extraccion.DatosKID(gastos_corrientes_pct_evidencia=evidencia)
    assert extraccion.verificar_evidencias(datos, texto) == {"gastos_corrientes_pct": esperado}
