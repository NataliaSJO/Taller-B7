"""Regresión de las frases partidas en las tablas de escenarios de los KID."""

import sys
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pdf_markdown.pdf_a_markdown import normalizar_tablas_escenarios

TABLA = """|Periodo de mantenimiento recom<br>Inversión: €10.000|endado: 5 años||
|---|---|---|
|Escenarios|En caso de<br>salida después de 1 año|En caso de<br>salida después de 5 años|
|MÍNIMO:No hay un rendimiento mí|nimo garantizado.||
|Podría perder parte o la totalidad d|e su inversión.||
|TENSIÓN|||
|Lo que podría recibir tras los costes|3.900EUR|3.080EUR|
|Rendimiento medio cada año|-61,01%|-21,00%|
"""


def documento():
    doc = pymupdf.open()
    pagina = doc.new_page()
    pagina.insert_text((30, 30), "\n".join([
        "Periodo de mantenimiento recomendado: 5 años",
        "Inversión: €10.000",
        "MÍNIMO: No hay un rendimiento mínimo garantizado.",
        "Podría perder parte o la totalidad de su inversión.",
    ]), fontname="tiro", encoding=0)
    return doc


def test_recupera_frases_y_conserva_datos():
    with documento() as doc:
        # La fuente PDF estándar no incorpora el euro: usar el mismo texto
        # en ambas representaciones para esta prueba sin fuentes externas.
        texto = doc[0].get_text()
        inversion = next(linea for linea in texto.splitlines() if linea.startswith("Inversión:"))
        tabla = TABLA.replace("Inversión: €10.000", inversion)
        resultado = normalizar_tablas_escenarios("Antes\n\n" + tabla + "\nDespués", doc)
        assert "Periodo de mantenimiento recomendado: 5 años\n" in resultado
        assert "MÍNIMO: No hay un rendimiento mínimo garantizado.\n" in resultado
        assert "Podría perder parte o la totalidad de su inversión.\n" in resultado
        assert "|Escenarios|" in resultado
        assert resultado.index("|Escenarios|") < resultado.index("|---|---|---|")
        assert tabla[tabla.index("|TENSIÓN"):].strip() in resultado
        assert resultado.startswith("Antes\n\n") and resultado.endswith("Después")
        assert normalizar_tablas_escenarios(resultado, doc) == resultado


def test_sin_evidencia_o_tabla_distinta_no_se_modifica():
    with pymupdf.open() as doc:
        doc.new_page()
        assert normalizar_tablas_escenarios(TABLA, doc) == TABLA
    with documento() as doc:
        otra = TABLA.replace("Escenarios", "Costes")
        assert normalizar_tablas_escenarios(otra, doc) == otra
