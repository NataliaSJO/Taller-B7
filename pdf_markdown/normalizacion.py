"""Reparaciones conservadoras del Markdown contrastadas con el texto del PDF."""

import re
from collections import Counter

import pymupdf


def sin_formato(texto: str) -> str:
    return re.sub(r"[*~`]|</?(?:mark|u|sup)\b[^>]*>", "", texto)


def compacto(texto: str) -> str:
    return re.sub(r"\s+|<br\s*/?>", "", sin_formato(texto))


def reconstruir_fila(fila: str, lineas: set[str]) -> str:
    """Reúne fragmentos entre columnas aunque haya otras líneas intercaladas.

    Cada unión debe existir literalmente en una línea del PDF. Nunca reúne
    importes; la primera unión exige una palabra partida, una etiqueta con ':'
    o un título/aviso completo reconocido. Las continuaciones de esa frase
    pueden cruzar espacios entre palabras.
    """
    celdas = [re.split(r"<br\s*/?>", celda) for celda in fila.split("|")]
    fuentes = [(linea, re.sub(r"\s+", "", linea)) for linea in sorted(lineas)]
    lineas_completas = {compacta for _, compacta in fuentes}
    unidos = set()

    def recuperar(texto):
        clave = compacto(texto)
        resultados = set()
        for original, compacta in fuentes:
            posicion = compacta.find(clave)
            if posicion < 0:
                continue
            indices = [i for i, letra in enumerate(original) if not letra.isspace()]
            resultados.add(original[indices[posicion]:indices[posicion + len(clave) - 1] + 1])
        return next(iter(resultados)) if len(resultados) == 1 else None

    cambio = True
    while cambio:
        cambio = False
        for i in range(1, len(celdas) - 2):
            for j in range(i + 1, len(celdas) - 1):
                if any(any(fragmento.strip() for fragmento in celda) for celda in celdas[i + 1:j]):
                    break
                for a_idx, a_raw in enumerate(celdas[i]):
                    a = sin_formato(a_raw).strip()
                    if not a:
                        continue
                    for b_idx, b_raw in enumerate(celdas[j]):
                        b = sin_formato(b_raw).strip()
                        if not b or not re.search(r"[a-záéíóúñ]", a + b, re.IGNORECASE):
                            continue
                        recuperado = recuperar(a + b)
                        if not recuperado:
                            continue
                        # Si el PDF tiene un espacio en la frontera, no hay palabra partida.
                        frontera = len(compacto(a))
                        indices = [k for k, letra in enumerate(recuperado) if not letra.isspace()]
                        partido = (a[-1].isalpha() and b[0].isalpha()
                                   and indices[frontera] == indices[frontera - 1] + 1)
                        titulo_completo = (a.startswith((
                            "Costes corrientes", "Costes recurrentes", "Costes accesorios",
                            "Periodo de mantenimiento", "Costes únicos",
                            "No hay una rentabilidad", "No hay un rendimiento",
                            "MÍNIMO:", "Mínimo:", "Podría perder", "En caso de salida",
                        )) and compacto(a + b) in lineas_completas)
                        if not (partido or b == ":" or (i, a_idx) in unidos or titulo_completo):
                            continue
                        if not b[0].isalpha() and b != ":":
                            continue
                        celdas[i][a_idx] = recuperado
                        celdas[j][b_idx] = ""
                        unidos.add((i, a_idx))
                        cambio = True
                        a = recuperado
    if not unidos:
        return fila
    resultado = ["<br>".join(p for p in celda if p) for celda in celdas]
    # En estas tablas de costes de tres columnas el encabezado temporal
    # corresponde al importe, no a la descripción situada en la columna central.
    if (len(resultado) == 5 and sin_formato(resultado[1]).startswith("Costes únicos")
            and sin_formato(resultado[2]).startswith("En caso de salida después de")
            and not resultado[3]):
        resultado[2], resultado[3] = "", resultado[2]
    return "|".join(resultado)


def separar_avisos_escenarios(markdown: str) -> str:
    """Saca del cuerpo de tablas de tres columnas sus avisos de ancho completo."""
    def corregir(m):
        filas = m[0].splitlines()
        celdas = [fila.strip()[1:-1].split("|") for fila in filas]
        if any(len(celda) != 3 for celda in celdas):
            return m[0]
        cabecera = next((i for i, celda in enumerate(celdas)
                         if sin_formato(celda[0]).strip() == "Escenarios"
                         and all("salida" in c for c in celda[1:])), None)
        separador = next((i for i, celda in enumerate(celdas)
                          if all(re.fullmatch(r"\s*:?-{3,}:?\s*", c) for c in celda)), None)
        if cabecera is None or separador is None:
            return m[0]
        avisos, eliminar = [], {cabecera, separador}
        for i, celda in enumerate(celdas):
            if i in eliminar or any(c.strip() for c in celda[1:]):
                continue
            partes = re.split(r"<br\s*/?>", celda[0])
            if partes and all(sin_formato(p).strip().startswith((
                "Periodo de mantenimiento", "Inversión:", "MÍNIMO:", "Podría perder"
            )) for p in partes):
                avisos.extend(partes)
                eliminar.add(i)
        if not avisos:
            return m[0]
        return ("\n\n".join(avisos) + "\n\n" + "\n".join([
            filas[cabecera], filas[separador],
            *(fila for i, fila in enumerate(filas) if i not in eliminar),
        ]) + "\n")
    return re.sub(r"(?:^\|[^\n]*\|[ \t]*(?:\n|$))+", corregir, markdown, flags=re.MULTILINE)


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

    # Conserva las columnas de datos y recupera las líneas intercaladas.
    markdown = re.sub(
        r"^\|[^\n]*\|", lambda m: reconstruir_fila(m[0], lineas), markdown, flags=re.MULTILINE
    )
    markdown = separar_avisos_escenarios(markdown)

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
