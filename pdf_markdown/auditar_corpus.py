"""Regenera y comprueba PDF locales, sin AWS ni llamadas a modelos.

Uso: python -m pdf_markdown.auditar_corpus .cache/corpus/download .cache/auditoria
La caché conserva el resultado bruto y el PDF con OCR para repetir las comprobaciones.
"""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

import pymupdf
import pymupdf4llm

from pdf_markdown.normalizacion import compacto, isin_valido, normalizar_markdown
from pdf_markdown.pdf_a_markdown import normalizar_tablas_escenarios
from structured_output.preparacion import texto_para_extraccion


def caracteres(texto):
    texto = re.sub(r"<!-- (?:Start|End) of picture text -->", "", texto)
    texto = re.sub(r"^\|[ :|\-]+\|[ \t]*$", "", texto, flags=re.MULTILINE)
    return Counter(compacto(texto).replace("|", ""))


def auditar(origen: Path, destino: Path) -> list[dict]:
    resultados = []
    for pdf in sorted(origen.rglob("*.pdf")):
        relativa = pdf.relative_to(origen)
        bruto = destino / "bruto" / relativa.with_suffix(".md")
        ocr = destino / "ocr" / relativa
        salida = destino / "markdown" / relativa.with_suffix(".md")
        for ruta in (bruto, ocr, salida):
            ruta.parent.mkdir(parents=True, exist_ok=True)
        if not (bruto.exists() and ocr.exists()):
            with pymupdf.open(pdf) as doc:
                texto = pymupdf4llm.to_markdown(doc, ocr_language="spa", show_progress=False,
                                              use_ocr=True, force_ocr=False)
                bruto.write_text(texto, encoding="utf-8")
                doc.save(ocr)
        texto = bruto.read_text(encoding="utf-8")
        with pymupdf.open(ocr) as doc:
            nuevo = normalizar_markdown(normalizar_tablas_escenarios(texto, doc), doc)
            isins = sorted(set(re.findall(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b",
                                         "\n".join(p.get_text() for p in doc))))
            idempotente = normalizar_markdown(nuevo, doc) == nuevo
        reducido = texto_para_extraccion(nuevo)
        fila = {
            "documento": relativa.as_posix(), "caracteres_conservados": caracteres(texto) == caracteres(nuevo),
            "idempotente": idempotente, "isin": isins,
            "isin_correctos": bool(isins) and all(isin_valido(i) and i in reducido for i in isins),
            "tachados_antes": texto.count("~"), "tachados_despues": nuevo.count("~"),
            "caracteres_completos": len(nuevo), "caracteres_modelo": len(reducido),
            "costes_salida_en_fila": "La comisión de salida es de" not in nuevo or bool(re.search(
                r"^\|\*\*Costes de salida\*\*\|La comisión de salida es de[^\n]+", nuevo, re.MULTILINE)),
        }
        salida.write_text(nuevo, encoding="utf-8")
        resultados.append(fila)
        print(json.dumps(fila, ensure_ascii=True), flush=True)
    (destino / "informe.json").write_text(json.dumps(resultados, ensure_ascii=False, indent=2), encoding="utf-8")
    return resultados


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origen", type=Path)
    parser.add_argument("destino", type=Path)
    args = parser.parse_args()
    resultados = auditar(args.origen, args.destino)
    raise SystemExit(0 if resultados and all(
        r["caracteres_conservados"] and r["idempotente"] and r["isin_correctos"]
        and r["costes_salida_en_fila"] for r in resultados
    ) else 1)
