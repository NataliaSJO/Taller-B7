"""Azvalor: una ficha por fondo con el enlace «Folleto simplificado (DFP)».

El nombre del PDF lleva la fecha, así que la URL se lee siempre del HTML.
"""

from urllib.parse import urljoin, urlparse

from base import KID, Documento, normalizar, obtener_arbol

URL_LISTADO = "https://www.azvalor.com/fondos-de-inversion/"
TEXTO_KID = "folleto simplificado (dfp)"


def leer_fondos(arbol) -> list[str]:
    """URLs de las fichas (/fondos-de-inversion/<slug>/), sin repetir."""
    urls = {}
    for href in arbol.xpath("//a/@href"):
        url = urljoin(URL_LISTADO, href)
        partes = [p for p in urlparse(url).path.split("/") if p]
        if len(partes) == 2 and partes[0] == "fondos-de-inversion":
            urls[url] = None
    return list(urls)


def leer_documentos(arbol, url_fondo: str) -> list[Documento]:
    slug = [p for p in urlparse(url_fondo).path.split("/") if p][-1]
    for a in arbol.xpath("//a[contains(@href, '.pdf')]"):
        if normalizar(a.text_content()) == TEXTO_KID:
            return [Documento(slug, KID, urljoin(url_fondo, a.get("href")))]
    return []


def listar_fondos(session) -> list[str]:
    return leer_fondos(obtener_arbol(session, URL_LISTADO))
