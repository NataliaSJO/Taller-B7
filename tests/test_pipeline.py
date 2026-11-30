"""Pruebas sin red ni AWS: lectura del HTML de cada gestora y utilidades comunes."""

import sys
from pathlib import Path

import pytest
from lxml import html

RAIZ = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RAIZ), str(RAIZ / "webscrapper")]

import descargar_kids
import gestora_azvalor
import gestora_bestinver
import gestora_cobas

from common import almacenamiento_s3 as alm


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


def test_bestinver_respaldo():
    arbol = html.fromstring(
        '<html><body><main><a href="/kid.pdf">Datos fundamentales</a>'
        '<a href="/ficha.pdf">Ficha del fondo</a><a href="/otro.pdf">Folleto</a></main></body></html>'
    )
    docs = gestora_bestinver.leer_documentos(arbol, "https://www.bestinver.es/fondos-de-inversion/bestinfond/")
    assert [d.tipo for d in docs] == ["datos_fundamentales", "ficha_fondo"]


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
