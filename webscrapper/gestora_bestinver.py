"""Bestinver: una ficha por fondo con «Datos fundamentales» (KID) y «Ficha del fondo».

Adaptado del repositorio de referencia (Ardark27/pipeline-fondos).

AVISO: https://www.bestinver.es/robots.txt contiene «Disallow: /*.pdf$». Por eso esta gestora
no está en la programación automática (variable gestoras_programadas de Terraform).
"""

from urllib.parse import urljoin, urlparse

from base import FICHA, KID, Documento, normalizar, obtener_arbol

URL_LISTADO = "https://www.bestinver.es/fondos-de-inversion/"
XPATH_LISTA_FONDOS = "/html/body/div[1]/footer/div[2]/div/div[1]/div/ul"
XPATH_LISTA_DOCUMENTOS = "/html/body/div[1]/div/main/section[4]/div[1]/div[2]/ul"

# Texto del enlace (normalizado) -> sufijo del fichero descargado
DOCUMENTOS_OBJETIVO = {"datos fundamentales": KID, "ficha del fondo": FICHA}


def leer_fondos(arbol) -> list[str]:
    listas = arbol.xpath(XPATH_LISTA_FONDOS)
    if listas:
        enlaces = listas[0].xpath(".//a[@href]")
    else:
        print("[aviso] XPath de la lista de fondos no encontrado, usando respaldo.")
        enlaces = arbol.xpath("//footer//a[contains(@href, '/fondos-de-inversion/')]")
    urls = {}
    for a in enlaces:
        url = urljoin(URL_LISTADO, a.get("href"))
        partes = [p for p in urlparse(url).path.split("/") if p]
        if len(partes) == 2 and partes[0] == "fondos-de-inversion":
            urls[url] = None
    return list(urls)


def leer_documentos(arbol, url_fondo: str) -> list[Documento]:
    slug = [p for p in urlparse(url_fondo).path.split("/") if p][-1]
    listas = arbol.xpath(XPATH_LISTA_DOCUMENTOS)
    if listas:
        enlaces = listas[0].xpath(".//a[@href]")
    else:
        print("    [aviso] XPath de documentos no encontrado, usando respaldo.")
        enlaces = arbol.xpath("//main//a[contains(@href, '.pdf')]")
    encontrados = {}
    for a in enlaces:
        tipo = DOCUMENTOS_OBJETIVO.get(normalizar(a.text_content()))
        if tipo and tipo not in encontrados:
            encontrados[tipo] = Documento(slug, tipo, urljoin(url_fondo, a.get("href")))
    return list(encontrados.values())


def listar_fondos(session) -> list[str]:
    return leer_fondos(obtener_arbol(session, URL_LISTADO))
