"""Regresiones sin AWS para reparaciones respaldadas por el PDF."""

import re

import pymupdf
import pytest

from pdf_markdown.normalizacion import isin_valido, normalizar_markdown, reparar_costes


def convertir(texto_pdf, markdown):
    with pymupdf.open() as doc:
        pagina = doc.new_page()
        pagina.insert_text((30, 30), texto_pdf)
        return normalizar_markdown(markdown, doc)


def caracteres(texto):
    texto = re.sub(r"</?mark>|<br\s*/?>", "", texto)
    return re.sub(r"[\s|~*`]", "", texto)


def test_repara_palabra_conservando_columnas_y_caracteres():
    original = "|Fecha del document|o: 01/12/2026||\n|Gastos|1,20 %|"
    resultado = convertir("Fecha del documento: 01/12/2026\nGastos 1,20 %", original)
    assert resultado == "|Fecha del documento: 01/12/2026|||\n|Gastos|1,20 %|"
    assert caracteres(resultado) == caracteres(original)
    assert convertir("Fecha del documento: 01/12/2026\nGastos 1,20 %", resultado) == resultado


def test_no_une_sin_evidencia():
    original = "|Fecha del document|o: 01/12/2026|"
    assert convertir("Otro documento", original) == original


def test_tachado_solo_con_palabra_en_pdf():
    original = "<mark>senc~il~lo</mark>\n~errata~"
    assert convertir("sencillo", original) == "sencillo\n~errata~"


@pytest.mark.parametrize("codigo", ["ES0112611001", "US0378331005"])
def test_isin_con_control_y_evidencia(codigo):
    assert isin_valido(codigo)
    original = "ISIN: " + codigo[:5] + "<br>" + codigo[5:]
    resultado = convertir("ISIN: " + codigo, original)
    assert resultado == "ISIN: " + codigo
    assert caracteres(resultado) == caracteres(original)
    assert convertir("Sin codigo", original) == original


def test_no_corrige_digitos_isin_invalidos():
    assert not isin_valido("US0378331006")
    original = "ISIN: US0378 331006"
    assert convertir("ISIN: US0378331006", original) == original


@pytest.mark.parametrize("variante", ["entrada", "sin_etiqueta", "fusionada"])
def test_costes_conserva_frases_importes_y_excepciones(variante):
    entrada = "No hay comisión de entrada para este producto."
    salida = "La comisión de salida es de 4,00% para participaciones con antigüedad menor a 1 año"
    excepcion = "excepto traspasos en el fondo o a IIC de esta gestora."
    filas = {
        "entrada": f"|**Costes de entrada**|{salida}<br>{entrada}|0 €|\n|**Costes de salida**|{excepcion}|400 €|\n",
        "sin_etiqueta": f"|**Costes de entrada**|{entrada}|0 €|\n||{salida}||\n|**Costes de salida**|{excepcion}|400 €|\n",
        "fusionada": f"|**Costes de entrada**<br>**Costes de salida**|{salida}<br>{excepcion}<br>{entrada}|0 €<br>400 €|\n",
    }
    original = filas[variante] + "|**Costes recurrentes**|||\n"
    esperado = (f"|**Costes de entrada**|{entrada}|0 €|\n"
                f"|**Costes de salida**|{salida}<br>{excepcion}|400 €|\n|**Costes recurrentes**|||\n")
    assert reparar_costes(original, {entrada, salida, excepcion}) == esperado
    assert reparar_costes(original, set()) == original
    assert reparar_costes(esperado, {entrada, salida, excepcion}) == esperado


def test_fragmento_con_salto_y_negrita():
    original = "|**Fecha document**|**o:**<br>31/12/2025|"
    assert convertir("Fecha documento:", original) == "|Fecha documento:|31/12/2025|"


def test_tachados_con_espacios_no_dejan_marcas_huerfanas():
    texto = "Es sencillo de comprender. QUE ES ESTE PRODUCTO?"
    original = "Es senc ~~il~~ lo de comprende ~~r. Q~~ UE ES ESTE PRODUCT ~~O?~~"
    resultado = convertir(texto, original)
    assert "~" not in resultado
    assert "sencillo" in resultado
    assert caracteres(resultado) == caracteres(original)
