"""Selección del cuerpo del KID para el modelo, sin modificar el original."""

import re


def texto_para_extraccion(texto: str) -> str:
    """Excluye un anexo histórico explícito sin modificar el Markdown almacenado.

    No recorta por una mención a escenarios dentro del cuerpo del KID.
    Si no se reconoce el título del anexo, conserva todo el documento.
    """
    titulo = re.search(
        r"^[ \t#*]*(?:ANEXO(?:[ \t]+[A-Z0-9IVX]+)?[ \t:—–.\-]*)"
        r"(?:<br\s*/?>|[ \t\r\n#*])*"
        r"(?:ESCENARIOS[ \t]+(?:DE[ \t]+RENTABILIDAD[ \t]+)?HIST[ÓO]RICOS|"
        r"(?:INFORMACI[ÓO]N[ \t]+)?HIST[ÓO]RICA[ \t]+DE[ \t]+ESCENARIOS)\b",
        texto, flags=re.MULTILINE | re.IGNORECASE,
    )
    if titulo and texto[:titulo.start()].strip():
        return texto[:titulo.start()].rstrip()
    # Cobas vuelve a identificar el producto en una tabla al comenzar el anexo.
    # Exigir el cierre del KID y las fechas de cálculo evita cortar sus escenarios.
    cierre = re.search(r"Otros datos de inter[eé]s", texto, re.IGNORECASE)
    if cierre:
        for tabla in re.finditer(r"(?:^\|[^\n]*\|[ \t]*\n)+", texto[cierre.end():], re.MULTILINE):
            limpio = re.sub(r"[*|]|<[^>]+>", "", tabla[0])
            resto = texto[cierre.end() + tabla.start():]
            if ("PRODUCTO" in limpio and "ISIN:" in limpio and "Cobas" in resto
                    and re.search(r"Escenarios de[ |*]*rentabilidad", resto[:2000])
                    and "de actualización de cálculo:" in resto):
                return texto[:cierre.end() + tabla.start()].rstrip()
    return texto


