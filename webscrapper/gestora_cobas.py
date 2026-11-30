"""Cobas AM: una ficha por fondo con un bloque de documentos por clase (A, B, C, D).

Cada bloque `article.download-docs` tiene un título («Documentación fondo - Cobas Iberia FI
Clase A») y un enlace «PRIIP pdf». El mismo nombre de PDF se repite en todas las clases, así
que el slug se forma con el título del bloque. Solo se recorren los productos de
/productos/inversion-libre/: quedan fuera los planes de pensiones y la SICAV de Luxemburgo.
"""

import re
from urllib.parse import urljoin, urlparse

from base import KID, Documento, a_slug, normalizar, obtener_arbol

URL_LISTADO = "https://www.cobasam.com/productos/"


def leer_fondos(arbol) -> list[str]:
    """URLs de las fichas (/productos/inversion-libre/<slug>/), sin repetir."""
    urls = {}
    for href in arbol.xpath("//a/@href"):
        url = urljoin(URL_LISTADO, href)
        partes = [p for p in urlparse(url).path.split("/") if p]
        if len(partes) == 3 and partes[:2] == ["productos", "inversion-libre"]:
            urls[url] = None
    return list(urls)


def leer_documentos(arbol, url_fondo: str) -> list[Documento]:
    documentos = []
    for bloque in arbol.xpath("//article[contains(@class, 'download-docs')]"):
        titulos = bloque.xpath(".//*[self::h1 or self::h2 or self::h3 or self::h4 or self::p]")
        titulo = titulos[0].text_content() if titulos else ""
        slug = a_slug(re.sub(r"^documentacion fondo -", "", normalizar(titulo)))
        for a in bloque.xpath(".//a[contains(@href, '.pdf')]"):
            if slug and normalizar(a.text_content()).startswith("priip"):
                documentos.append(Documento(slug, KID, urljoin(url_fondo, a.get("href"))))
                break
    return documentos


def listar_fondos(session) -> list[str]:
    return leer_fondos(obtener_arbol(session, URL_LISTADO))
