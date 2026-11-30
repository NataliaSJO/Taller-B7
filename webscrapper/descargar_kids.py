"""Etapa 1: descarga los documentos de una gestora y los guarda en S3.

Destino: s3://<bucket>/download/<gestora>/<AAAAMMDD>/<slug>_<tipo>.pdf, con la URL de origen,
el momento de descarga y el SHA-256 en los metadatos del objeto.

Uso:
    python webscrapper/descargar_kids.py azvalor --listar      # solo lista, no descarga ni usa AWS
    python webscrapper/descargar_kids.py cobas [--bucket B] [--fecha AAAAMMDD] [--delay 1.0]

Gestora nueva: crear gestora_<nombre>.py con listar_fondos y leer_documentos y registrarla
en GESTORAS.
"""

import argparse
import hashlib
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

import requests
from botocore.exceptions import BotoCoreError, ClientError
from requests.utils import requote_uri

# La carpeta del script y la raíz del repo, para importar los scrapers y el paquete común
sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import gestora_azvalor
import gestora_bestinver
import gestora_cobas
from base import Documento, crear_sesion, descargar_pdf, obtener_arbol

from common import almacenamiento_s3 as alm

GESTORAS = {
    "azvalor": gestora_azvalor,
    "bestinver": gestora_bestinver,
    "cobas": gestora_cobas,
}


def listar_documentos(session, prefijo: str, delay: float) -> tuple[list[Documento], list[dict]]:
    """Documentos publicados por la gestora y fallos al abrir fichas."""
    if prefijo not in GESTORAS:
        raise ValueError(f"gestora desconocida '{prefijo}', opciones: {', '.join(GESTORAS)}")
    gestora = GESTORAS[prefijo]
    try:
        fondos = gestora.listar_fondos(session)
    except requests.RequestException as e:
        raise alm.ErrorEtapa(f"no se puede abrir el listado de {prefijo}: {e}") from e

    documentos, fallos = [], []
    for url in fondos:
        time.sleep(delay)
        try:
            encontrados = gestora.leer_documentos(obtener_arbol(session, url), url)
        except requests.RequestException as e:
            fallos.append({"fondo": url, "detalle": f"página: {e}"})
            continue
        print(f"- {url}: {len(encontrados)} documentos")
        documentos.extend(encontrados)

    # Dos documentos con el mismo nombre se pisarían en S3 sin avisar
    vistos = set()
    for doc in documentos:
        if (doc.slug, doc.tipo) in vistos:
            raise alm.ErrorEtapa(f"nombre de documento repetido: {doc.slug}_{doc.tipo}")
        vistos.add((doc.slug, doc.tipo))
    if not documentos:
        raise alm.ErrorEtapa(f"{prefijo}: ningún documento encontrado; ¿ha cambiado la web?")
    return documentos, fallos


def descargar_documentos(
    bucket: str = alm.BUCKET_POR_DEFECTO,
    prefijo: str = alm.PREFIJO_POR_DEFECTO,
    fecha: str | None = None,
    delay: float = 1.0,
) -> dict:
    """Descarga los documentos de la gestora `prefijo`. El resumen es el evento de la etapa 2."""
    fecha = alm.comprobar_fecha(fecha) if fecha else date.today().strftime("%Y%m%d")
    carpeta_s3 = alm.carpeta(alm.CARPETA_DESCARGA, prefijo, fecha)
    s3 = alm.conectar(bucket)
    session = crear_sesion()
    documentos, fallos = listar_documentos(session, prefijo, delay)

    subidos = []
    for doc in documentos:
        clave = f"{carpeta_s3}/{doc.slug}_{doc.tipo}.pdf"
        time.sleep(delay)
        try:
            contenido = descargar_pdf(session, doc.url)
            alm.escribir(s3, bucket, clave, contenido, "application/pdf", {
                "url-origen": requote_uri(doc.url),  # los metadatos de S3 solo admiten ASCII
                "fecha-descarga": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "sha256": hashlib.sha256(contenido).hexdigest(),
            })
        except (requests.RequestException, ValueError, BotoCoreError, ClientError) as e:
            print(f"    [error] {clave}: {e}")
            fallos.append({"fondo": doc.slug, "detalle": f"{doc.tipo}: {e}"})
            continue
        print(f"    [ok] s3://{bucket}/{clave}")
        subidos.append(clave)

    print(f"\nSubidos {len(subidos)} documentos; fallos: {len(fallos)}.")
    if not subidos:
        raise alm.ErrorEtapa(f"{prefijo}: no se ha podido descargar ningún documento")
    return {
        "bucket": bucket, "prefijo": prefijo, "fecha": fecha, "carpeta": carpeta_s3,
        "claves": subidos, "fallos": fallos,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("gestora", choices=sorted(GESTORAS))
    parser.add_argument("--listar", action="store_true", help="Solo lista los documentos (no usa AWS)")
    parser.add_argument("--bucket", default=alm.BUCKET_POR_DEFECTO)
    parser.add_argument("--fecha", type=alm.fecha_valida, help="Carpeta AAAAMMDD (por defecto, hoy)")
    parser.add_argument("--delay", type=float, default=1.0, help="Segundos entre peticiones")
    args = parser.parse_args()
    try:
        if args.listar:
            documentos, fallos = listar_documentos(crear_sesion(), args.gestora, args.delay)
            for doc in documentos:
                print(f"{doc.slug}_{doc.tipo}.pdf <- {doc.url}")
            print(f"{len(documentos)} documentos; fallos: {len(fallos)}")
        else:
            fallos = descargar_documentos(args.bucket, args.gestora, args.fecha, args.delay)["fallos"]
    except alm.ErrorEtapa as e:
        print(f"[error] {e}")
        return 1
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
