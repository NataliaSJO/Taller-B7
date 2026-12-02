"""Reparaciones conservadoras del Markdown contrastadas con el texto del PDF."""

import re
from collections import Counter

import pymupdf


def sin_formato(texto: str) -> str:
    return re.sub(r"[*~`]|</?(?:mark|u|sup)\b[^>]*>", "", texto)


def compacto(texto: str) -> str:
    return re.sub(r"\s+|<br\s*/?>", "", sin_formato(texto))


def reparar_costes(markdown: str, lineas: set[str]) -> str:
    """Reubica las frases de entrada/salida de la tabla conocida de Cobas.

    Solo acepta dos conceptos, dos importes y frases presentes en el PDF.
    Comprueba también que no se ha perdido ni añadido ningún carácter.
    """
    def corregir(m):
        original = m[0]
        filas = [fila.strip()[1:-1].split("|") for fila in original.splitlines()]
        if any(len(f) != 3 for f in filas):
            return original
        conceptos = [sin_formato(c).strip() for f in filas for c in re.split(r"<br\s*/?>", f[0]) if c.strip()]
        importes = [c.strip() for f in filas for c in re.split(r"<br\s*/?>", f[2]) if c.strip()]
        partes = [c.strip() for f in filas for c in re.split(r"<br\s*/?>", f[1]) if c.strip()]
        if conceptos != ["Costes de entrada", "Costes de salida"] or len(importes) != 2:
            return original
        entradas = [p for p in partes if p.startswith("No hay comisión de entrada")]
        salidas = [p for p in partes if p not in entradas]
        if len(entradas) != 1 or not salidas or not salidas[0].startswith("La comisión de salida es de"):
            return original
        evidencia = [compacto(linea) for linea in lineas]
        if not all(any(compacto(p) in linea for linea in evidencia) for p in partes):
            return original
        resultado = (
            f"|**Costes de entrada**|{entradas[0]}|{importes[0]}|\n"
            f"|**Costes de salida**|{'<br>'.join(salidas)}|{importes[1]}|\n"
        )
        if Counter(compacto(original).replace("|", "")) != Counter(compacto(resultado).replace("|", "")):
            return original
        return resultado

    return re.sub(
        r"^\|\*\*Costes de entrada\*\*[^\n]*\n(?:\|[^\n]*\n)*?(?=\|\*\*Costes recurrentes)",
        corregir, markdown, flags=re.MULTILINE,
    )


def isin_valido(codigo: str) -> bool:
    """Comprueba la forma y el dígito de control de un ISIN, sin corregirlo."""
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", codigo):
        return False
    digitos = "".join(str(int(c, 36)) for c in codigo)
    return sum(sum(divmod(int(c) * (2 if i % 2 else 1), 10))
               for i, c in enumerate(reversed(digitos))) % 10 == 0


def normalizar_markdown(markdown: str, doc: pymupdf.Document) -> str:
    """Une fragmentos solo con evidencia literal; conserva las columnas numéricas.

    No adivina letras ni dígitos en documentos escaneados. Los ISIN se recomponen
    únicamente si están presentes en el PDF y su dígito de control es válido.
    """
    lineas_ordenadas = [
        " ".join("".join(span["text"] for span in linea["spans"]).split())
        for pagina in doc
        for bloque in pagina.get_text("dict")["blocks"]
        for linea in bloque.get("lines", [])
    ]
    lineas = set(lineas_ordenadas)
    palabras = {p for linea in lineas for p in re.findall(r"\w+", linea)}
    indice = {}
    for linea in lineas:
        indice.setdefault(re.sub(r"\s+", "", linea), set()).add(linea)

    # El resaltado es presentación; su contenido permanece literalmente.
    markdown = re.sub(r"</?mark\b[^>]*>", "", markdown, flags=re.IGNORECASE)
    markdown = re.sub(r"<!-- (?:Start|End) of picture text -->", "", markdown)

    def limpiar_tachados(linea):
        if "~" not in linea:
            return linea
        fragmentos = re.findall(r"~+([^~]+)~+", linea)
        if not fragmentos or not all(
            any(compacto(token) in compacto(fuente) for fuente in lineas)
            for fragmento in fragmentos for token in fragmento.split()
        ):
            return linea
        for palabra in sorted(palabras, key=lambda p: (-len(p), p)):
            if len(palabra) < 3:
                continue
            patron = r"(?<!\w)~*" + r"[ \t~]*".join(map(re.escape, palabra)) + r"~*(?!\w)"
            linea = re.sub(patron, lambda m: palabra if "~" in m[0] else m[0], linea)
        return linea.replace("~", "")

    markdown = "\n".join(limpiar_tachados(linea) for linea in markdown.split("\n"))
    markdown = reparar_costes(markdown, lineas)

    # Conserva el número de celdas. Solo reúne una línea completa identificada
    # de forma inequívoca en el PDF, cortada dentro de una palabra.
    def reparar_fila(m):
        celdas = m[0].split("|")
        for i in range(1, len(celdas) - 2):
            izquierda = re.split(r"<br\s*/?>", celdas[i])
            derecha = re.split(r"<br\s*/?>", celdas[i + 1])
            a, b = sin_formato(izquierda[-1]).strip(), sin_formato(derecha[0]).strip()
            candidatas = indice.get(compacto(a + b), set())
            if not a or not b or len(candidatas) != 1:
                continue
            partida = (a[-1].isalnum() and b[0].isalnum()
                       and re.search(r"\w+$", a)[0] + re.match(r"\w+", b)[0] in palabras)
            if partida or b == ":":
                celdas[i] = "<br>".join([*izquierda[:-1], next(iter(candidatas))])
                celdas[i + 1] = "<br>".join(derecha[1:])
        for inicio in range(1, len(celdas) - 2):
            for fin in range(len(celdas) - 2, inicio, -1):
                partes = [sin_formato(c).strip() for c in celdas[inicio:fin + 1]]
                if any("<br" in p or not p for p in partes):
                    continue
                candidatas = indice.get(re.sub(r"\s+", "", "".join(partes)), set())
                if len(candidatas) != 1:
                    continue
                linea = next(iter(candidatas))
                # Evita fundir celdas legítimas (p. ej. concepto y porcentaje).
                palabras_partidas = any(
                    a and b and a[-1].isalnum() and b[0].isalnum()
                    and re.search(r"\w+$", a)[0] + re.match(r"\w+", b)[0] in palabras
                    for a, b in zip(partes, partes[1:])
                )
                if palabras_partidas:
                    celdas[inicio:fin + 1] = [linea] + [""] * (fin - inicio)
                    break
        return "|".join(celdas)

    markdown = re.sub(r"^\|[^\n]*\|", reparar_fila, markdown, flags=re.MULTILINE)

    # Se permiten marcas y saltos dentro del código, pero no se mezclan celdas:
    # una reparación de celdas requiere la comprobación de líneas anterior.
    separador = r"(?:[ \t\r\n*~`]|<br\s*/?>)*"
    patron = r"(?<!\w)" + separador.join([r"[A-Z]"] * 2 + [r"[A-Z0-9]"] * 9 + [r"[0-9]"]) + r"(?!\w)"
    texto_pdf = "\n".join(lineas_ordenadas)

    def reparar_isin(m):
        codigo = re.sub(r"<br\s*/?>|[\s*~`]", "", m[0])
        evidencia = re.search(r"(?<!\w)" + r"\s*".join(codigo) + r"(?!\w)", texto_pdf)
        return codigo if isin_valido(codigo) and evidencia else m[0]

    return re.sub(patron, reparar_isin, markdown)
