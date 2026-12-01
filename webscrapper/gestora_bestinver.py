"""Bestinver: una ficha por fondo con el enlace «Datos fundamentales» (KID).

Adaptado del repositorio de referencia (Ardark27/pipeline-fondos), con dos cambios: el enlace se
busca por su texto, porque la ruta fija de la referencia ya no existe en varias fichas, y solo se
descarga el KID, no la ficha comercial.

AVISO: https://www.bestinver.es/robots.txt contiene «Disallow: /*.pdf$». El enunciado propone esta
fuente, así que se descarga solo de forma manual, con pausas y sin más documentos que los KID. No
está en la programación automática (variable gestoras_programadas de Terraform).
"""

from urllib.parse import urljoin, urlparse

from base import KID, Documento, normalizar, obtener_arbol

URL_LISTADO = "https://www.bestinver.es/fondos-de-inversion/"
TEXTO_KID = "datos fundamentales"


def leer_fondos(arbol) -> list[str]:
    """URLs de las fichas enlazadas en el pie (/fondos-de-inversion/<slug>/), sin repetir."""
    urls = {}
    for href in arbol.xpath("//footer//a/@href"):
        url = urljoin(URL_LISTADO, href)
        partes = [p for p in urlparse(url).path.split("/") if p]
        if len(partes) == 2 and partes[0] == "fondos-de-inversion":
            urls[url] = None
    return list(urls)


def leer_documentos(arbol, url_fondo: str) -> list[Documento]:
    slug = [p for p in urlparse(url_fondo).path.split("/") if p][-1]
    for a in arbol.xpath("//main//a[contains(@href, '.pdf')]"):
        if normalizar(a.text_content()) == TEXTO_KID:
            return [Documento(slug, KID, urljoin(url_fondo, a.get("href")))]
    return []


def listar_fondos(session) -> list[str]:
    return leer_fondos(obtener_arbol(session, URL_LISTADO))
