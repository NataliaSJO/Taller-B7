"""Código común de los scrapers. Cada gestora solo implementa `listar_fondos` y `leer_documentos`."""

import re
import unicodedata
from dataclasses import dataclass

import requests
from lxml import html
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# User-Agent identificable: no nos hacemos pasar por un navegador
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; taller-b7-fondos/1.0; practica-academica)",
    "Accept-Language": "es-ES,es;q=0.9",
}

KID = "datos_fundamentales"  # sufijo de los KID; la etapa 3 solo procesa estos

# Reintentos con espera creciente, solo ante errores temporales. Un 403 o un 418 es una negativa de
# la web y no se insiste.
REINTENTOS = Retry(
    total=3,
    backoff_factor=1,
    status_forcelist=(429, 500, 502, 503, 504),
    allowed_methods=("GET",),
    raise_on_status=False,
)


@dataclass(frozen=True)
class Documento:
    slug: str
    tipo: str
    url: str


def crear_sesion() -> requests.Session:
    session = requests.Session()
    session.headers.update(HEADERS)
    session.mount("https://", HTTPAdapter(max_retries=REINTENTOS))
    return session


def normalizar(texto: str) -> str:
    """Minúsculas, sin acentos y con espacios colapsados."""
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto).strip().lower()


def a_slug(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", normalizar(texto)).strip("-")


def obtener_arbol(session: requests.Session, url: str) -> html.HtmlElement:
    resp = session.get(url, timeout=30)
    resp.raise_for_status()
    return html.fromstring(resp.content)


def descargar_pdf(session: requests.Session, url: str) -> bytes:
    """Descarga un PDF en memoria; ValueError si lo recibido no es un PDF o está cortado."""
    resp = session.get(url, timeout=60)
    resp.raise_for_status()
    if not resp.content.startswith(b"%PDF"):
        raise ValueError("la respuesta no es un PDF")
    if b"%%EOF" not in resp.content[-2048:]:
        raise ValueError("el PDF está incompleto")
    return resp.content
