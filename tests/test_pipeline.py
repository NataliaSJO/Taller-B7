"""Pruebas sin red ni AWS: lectura del HTML de cada gestora y utilidades comunes."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from lxml import html
from pydantic import ValidationError

RAIZ = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RAIZ), str(RAIZ / "webscrapper"), str(RAIZ / "structured_output")]
# Las pruebas no llaman al modelo: basta con un sustituto de la librería
sys.modules.setdefault("langchain_aws", SimpleNamespace(ChatBedrockConverse=None))

import base
import descargar_kids
import extractor_kid
import gestora_azvalor
import gestora_bestinver
import gestora_cobas

from common import almacenamiento_s3 as alm


def test_anexo_solo_se_recorta_para_el_modelo():
    cuerpo = "KID\nISIN: ES0112611001\nCostes de salida: 0 %\n"
    anexo = "\n# ANEXO: ESCENARIOS HISTÓRICOS\nFecha: 2020\n"
    assert extractor_kid.texto_para_extraccion(cuerpo + anexo) == cuerpo.rstrip()
    assert extractor_kid.texto_para_extraccion(cuerpo + "Escenarios de rentabilidad") == cuerpo + "Escenarios de rentabilidad"
    assert extractor_kid.texto_para_extraccion(anexo) == anexo


def test_azvalor_lee_fondos_y_kid():
    listado = html.fromstring(
        '<div><a href="/fondos-de-inversion/">Todos</a><a href="/fondos-de-inversion/iberia/">A</a>'
        '<a href="/fondos-de-inversion/iberia/">B</a><a href="/fondos-de-pensiones/x/">C</a></div>'
    )
    assert gestora_azvalor.leer_fondos(listado) == ["https://www.azvalor.com/fondos-de-inversion/iberia/"]
    ficha = html.fromstring(
        '<div><a href="/f.pdf">Folleto completo</a><a href="/dfp.pdf"> Folleto simplificado (DFP) </a></div>'
    )
    docs = gestora_azvalor.leer_documentos(ficha, "https://www.azvalor.com/fondos-de-inversion/iberia/")
    assert [(d.slug, d.tipo, d.url) for d in docs] == [
        ("iberia", "datos_fundamentales", "https://www.azvalor.com/dfp.pdf")
    ]


def test_cobas_separa_las_clases():
    bloque = (
        '<article class="download-docs"><h3>Documentación fondo - Cobas Iberia FI Clase {c}</h3>'
        '<a href="https://x/{c}/folleto.pdf">Folleto</a><a href="https://x/{c}/dfi.pdf">PRIIP pdf</a></article>'
    )
    arbol = html.fromstring("<div>" + bloque.format(c="A") + bloque.format(c="B") + "</div>")
    docs = gestora_cobas.leer_documentos(arbol, "https://x/")
    assert [(d.slug, d.url) for d in docs] == [
        ("cobas-iberia-fi-clase-a", "https://x/A/dfi.pdf"),
        ("cobas-iberia-fi-clase-b", "https://x/B/dfi.pdf"),
    ]


def test_bestinver_lee_fondos_y_solo_el_kid():
    listado = html.fromstring(
        '<html><body><main><a href="/fondos-de-inversion/fuera-del-pie/">X</a></main><footer>'
        '<a href="/fondos-de-inversion/bestinfond/">A</a><a href="/fondos-de-inversion/bestinfond/">B</a>'
        '<a href="/fondos-de-inversion/">Todos</a><a href="/contacto/">C</a></footer></body></html>'
    )
    url = "https://www.bestinver.es/fondos-de-inversion/bestinfond/"
    assert gestora_bestinver.leer_fondos(listado) == [url]
    ficha = html.fromstring(
        '<html><body><main><a href="/ficha.pdf">Ficha del fondo</a><a href="/otro.pdf">Folleto</a>'
        '<a href="/kid.pdf?h=0.1 2"> Datos  Fundamentales </a></main></body></html>'
    )
    docs = gestora_bestinver.leer_documentos(ficha, url)
    assert [(d.slug, d.tipo, d.url) for d in docs] == [
        ("bestinfond", "datos_fundamentales", "https://www.bestinver.es/kid.pdf?h=0.1 2")
    ]


class SesionFalsa:
    def __init__(self, contenido):
        self.content = contenido

    def get(self, url, timeout):
        return self

    def raise_for_status(self):
        pass


def test_descargar_pdf_comprueba_el_contenido():
    pdf = b"%PDF-1.7 contenido %%EOF"
    assert base.descargar_pdf(SesionFalsa(pdf), "https://x/k.pdf") == pdf
    with pytest.raises(ValueError, match="no es un PDF"):
        base.descargar_pdf(SesionFalsa(b"<html>"), "https://x/k.pdf")
    with pytest.raises(ValueError, match="incompleto"):
        base.descargar_pdf(SesionFalsa(b"%PDF-1.7 a medias"), "https://x/k.pdf")


def test_reintenta_errores_temporales_pero_no_negativas():
    reintentos = base.crear_sesion().get_adapter("https://x/").max_retries
    assert reintentos.is_retry("GET", 503)
    assert not reintentos.is_retry("GET", 403)
    assert not reintentos.is_retry("GET", 418)


def test_gestora_desconocida():
    with pytest.raises(ValueError, match="gestora desconocida"):
        descargar_kids.listar_documentos(None, "otra", 0)


def test_sin_documentos_falla(monkeypatch):
    monkeypatch.setattr(gestora_cobas, "listar_fondos", lambda session: [])
    with pytest.raises(alm.ErrorEtapa, match="ha cambiado la web"):
        descargar_kids.listar_documentos(None, "cobas", 0)


def test_fecha_y_bucket():
    assert alm.comprobar_fecha("20261130") == "20261130"
    with pytest.raises(ValueError):
        alm.comprobar_fecha("30/11/2026")
    with pytest.raises(alm.ErrorEtapa, match="falta el bucket"):
        alm.conectar("")


def test_todos_los_campos_del_kid_admiten_null():
    datos = extractor_kid.DatosKID().model_dump()
    assert all(valor is None for valor in datos.values())
    anexo_a = {
        "isin", "nombre_producto", "nombre_clase", "gestora", "fecha_documento", "sri",
        "periodo_mantenimiento_anios", "gastos_corrientes_pct", "costes_entrada_pct", "costes_salida_pct",
    }
    assert anexo_a <= set(datos)
    # El modelo debe responder todos los campos, pero todos admiten null
    esquema = extractor_kid.DatosKID.model_json_schema()
    assert esquema["required"] == list(esquema["properties"])
    assert all({"type": "null"} in campo["anyOf"] for campo in esquema["properties"].values())


def test_el_prompt_describe_todos_los_campos():
    recibido = []

    class Modelo:
        def invoke(self, prompt):
            recibido.append(prompt)

    extractor_kid.extraer(Modelo(), "TEXTO DEL KID")
    assert recibido[0].endswith("TEXTO DEL KID")
    for nombre, campo in extractor_kid.DatosKID.model_fields.items():
        assert f"- {nombre}: {campo.description}" in recibido[0]


@pytest.mark.parametrize("campos", [{"sri": 0}, {"sri": 8}, {"isin": "ES123"}])
def test_el_esquema_rechaza_valores_imposibles(campos):
    with pytest.raises(ValidationError):
        extractor_kid.DatosKID(**campos)
