"""Transformación de los PDF descargados (KID y fichas) a Markdown con PyMuPDF.

Lee los PDF de  s3://<bucket>/download/<prefijo>/<AAAAMMDD>/<slug>_<tipo>.pdf
y guarda en     s3://<bucket>/markdown/<prefijo>/<AAAAMMDD>/<slug>_<tipo>.md

Usa pymupdf4llm, que conserva la estructura del documento (títulos, listas y tablas)
y aplica OCR (RapidOCR o Tesseract, el que esté instalado) en las páginas que lo necesitan.

Uso:
    python pdf_a_markdown.py                          # última fecha descargada de azvalor
    python pdf_a_markdown.py --fecha 20261119         # una fecha concreta
    python pdf_a_markdown.py bestinfond_datos_fundamentales.pdf   # solo esos ficheros
    python pdf_a_markdown.py --claves download/bestinver/20261119/bestinfond_datos_fundamentales.pdf
    python pdf_a_markdown.py --ocr siempre            # fuerza el OCR en todas las páginas
    python pdf_a_markdown.py --sobrescribir           # regenera los .md aunque estén al día

Un .md se reutiliza si se generó a partir del mismo PDF (SHA-256) y con la misma versión de la
conversión (huella de este código, de pymupdf4llm y de las opciones de OCR).
"""

import argparse
import re
import sys
from pathlib import Path, PurePosixPath

import pymupdf
import pymupdf4llm

# Raíz del repo en el path para poder importar el paquete común al ejecutar el script directamente
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import almacenamiento_s3 as alm
from pdf_markdown.normalizacion import normalizar_markdown

# Si cambia este código o la librería, los .md existentes se regeneran solos
VERSION_CONVERSION = alm.huella_codigo(
    [Path(__file__), Path(__file__).with_name("normalizacion.py")], pymupdf4llm.__version__
)

# Modos de OCR de la línea de comandos -> argumentos de pymupdf4llm.to_markdown
MODOS_OCR = {
    "auto": {"use_ocr": True, "force_ocr": False},  # OCR solo en las páginas que lo necesitan
    "siempre": {"use_ocr": True, "force_ocr": True},
    "nunca": {"use_ocr": False, "force_ocr": False},
}


def normalizar_tablas_escenarios(markdown: str, doc: pymupdf.Document) -> str:
    """Recupera filas de ancho completo solo si coinciden con líneas del PDF.

    No modifica tablas desconocidas ni intenta adivinar texto en páginas escaneadas.
    Los datos de los escenarios se conservan literalmente.
    """
    lineas_pdf = {
        " ".join("".join(span["text"] for span in linea["spans"]).split())
        for pagina in doc
        for bloque in pagina.get_text("dict")["blocks"]
        for linea in bloque.get("lines", [])
    }

    def compacto(texto: str) -> str:
        return re.sub(r"\s+", "", texto)

    def recuperar(texto: str) -> str | None:
        candidatas = [linea for linea in lineas_pdf if compacto(linea) == compacto(texto)]
        return candidatas[0] if len(candidatas) == 1 else None

    def corregir(coincidencia: re.Match) -> str:
        tabla = coincidencia.group()
        filas = tabla.splitlines()
        celdas = [[celda.strip() for celda in fila.strip()[1:-1].split("|")] for fila in filas]
        if len(celdas) < 6 or any(len(fila) != 3 for fila in celdas):
            return tabla
        if not (celdas[0][0].startswith("Periodo de mantenimiento")
                and celdas[2][0] == "Escenarios"
                and all("salida" in celda for celda in celdas[2][1:])
                and celdas[3][0].startswith("MÍNIMO:")):
            return tabla
        if not all(re.fullmatch(r":?-{3,}:?", celda) for celda in celdas[1]):
            return tabla

        # La inversión puede estar intercalada en la primera celda del título.
        partes = [parte.strip() for celda in celdas[0] for parte in re.split(r"<br\s*/?>", celda)]
        inversiones = [parte for parte in partes if parte.startswith("Inversión:")]
        if len(inversiones) != 1:
            return tabla
        inversion = recuperar(inversiones[0])
        periodo = recuperar("".join(parte for parte in partes if parte != inversiones[0]))
        minimo = recuperar("".join(celdas[3]))
        aviso = recuperar("".join(celdas[4]))
        if not (periodo and inversion and minimo and aviso and aviso.startswith("Podría perder")):
            return tabla

        return (
            f"{periodo}\n\n{inversion}\n\n{minimo}\n{aviso}\n\n"
            + "\n".join([filas[2], filas[1], *filas[5:]]) + "\n"
        )

    return re.sub(r"(?:^\|[^\n]*\|[ \t]*(?:\n|$))+", corregir, markdown, flags=re.MULTILINE)


def pdf_a_markdown(contenido_pdf: bytes, modo_ocr: str = "auto", idioma: str = "spa") -> str:
    """Convierte un PDF (en memoria) a texto Markdown."""
    with pymupdf.open(stream=contenido_pdf, filetype="pdf") as doc:
        markdown = pymupdf4llm.to_markdown(
            doc,
            ocr_language=idioma,
            show_progress=False,
            **MODOS_OCR[modo_ocr],
        )
        return normalizar_markdown(normalizar_tablas_escenarios(markdown, doc), doc)


def convertir_pdfs(
    bucket: str = alm.BUCKET_POR_DEFECTO,
    prefijo: str = alm.PREFIJO_POR_DEFECTO,
    fecha: str | None = None,
    ficheros: list[str] | None = None,
    modo_ocr: str = "auto",
    idioma: str = "spa",
    sobrescribir: bool = False,
    claves: list[str] | None = None,
) -> dict:
    """Convierte a Markdown los PDF de download/<prefijo>/<fecha>/ y los sube a markdown/.

    `fecha` por defecto es la más reciente en download/. Para no convertir toda la carpeta,
    `ficheros` limita la conversión a esos nombres de PDF y `claves` a esas claves de S3
    (la salida de la etapa 1); no se pueden usar los dos a la vez.
    Devuelve un resumen con los convertidos, omitidos y fallos, y en `claves` los .md listos
    (convertidos y omitidos), que es el evento de entrada de la etapa 3 (`extraer_kids`).
    Se omiten los .md al día (mismo PDF y misma versión de la conversión), salvo con `sobrescribir`.
    """
    if modo_ocr not in MODOS_OCR:
        raise ValueError(f"modo de OCR no válido '{modo_ocr}', opciones: {', '.join(MODOS_OCR)}")
    if ficheros and claves is not None:
        raise ValueError("indica 'ficheros' o 'claves', no los dos")

    s3 = alm.conectar(bucket)
    fecha = alm.resolver_fecha(s3, bucket, alm.CARPETA_DESCARGA, prefijo, fecha)
    origen = alm.carpeta(alm.CARPETA_DESCARGA, prefijo, fecha)
    destino = alm.carpeta(alm.CARPETA_MARKDOWN, prefijo, fecha)
    print(f"Origen:  s3://{bucket}/{origen}/")
    print(f"Destino: s3://{bucket}/{destino}/\n")

    claves_pdf = alm.listar_claves(s3, bucket, origen, ".pdf")
    if claves is not None:
        pedidas = set(claves)
        claves_pdf = [c for c in claves_pdf if c in pedidas]
        for falta in sorted(pedidas - set(claves_pdf)):
            print(f"AVISO: no existe '{falta}' en s3://{bucket}/{origen}/")
    elif ficheros:
        pedidos = set(ficheros)
        claves_pdf = [c for c in claves_pdf if PurePosixPath(c).name in pedidos]
        for falta in sorted(pedidos - {PurePosixPath(c).name for c in claves_pdf}):
            print(f"AVISO: no existe '{falta}' en s3://{bucket}/{origen}/")
    if not claves_pdf:
        raise alm.ErrorEtapa(f"no se ha encontrado ningún PDF que convertir en s3://{bucket}/{origen}/")

    version = alm.huella_codigo([], VERSION_CONVERSION, modo_ocr, idioma)

    convertidos, omitidos, fallos = [], [], []
    for i, clave_pdf in enumerate(claves_pdf, 1):
        nombre = PurePosixPath(clave_pdf).name
        clave_md = f"{destino}/{PurePosixPath(clave_pdf).stem}.md"
        try:
            # El SHA-256 del PDF lo guarda la etapa 1 al descargarlo
            huella_pdf = (alm.metadatos(s3, bucket, clave_pdf) or {}).get("sha256")
            if not sobrescribir and huella_pdf and alm.al_dia(
                s3, bucket, clave_md, {"pdf-sha256": huella_pdf, "version-conversion": version}
            ):
                print(f"[{i}/{len(claves_pdf)}] {nombre}: el .md está al día, se omite")
                omitidos.append(clave_md)
                continue
            print(f"[{i}/{len(claves_pdf)}] {nombre} -> s3://{bucket}/{clave_md}")
            contenido = alm.leer(s3, bucket, clave_pdf)
            markdown = pdf_a_markdown(contenido, modo_ocr, idioma)
            alm.escribir(
                s3, bucket, clave_md, markdown.encode("utf-8"),
                "text/markdown; charset=utf-8",
                {"pdf-origen": clave_pdf, "pdf-sha256": alm.sha256(contenido), "version-conversion": version},
            )
            convertidos.append(clave_md)
        except Exception as error:  # un PDF corrupto o un fallo de S3 no debe parar el resto
            print(f"    ERROR: {error}")
            fallos.append({"fichero": nombre, "error": str(error)})

    print("\nResumen:")
    print(f"  Convertidos y subidos: {len(convertidos)}")
    print(f"  Omitidos (al día): {len(omitidos)}")
    print(f"  Fallos: {len(fallos)}")
    for fallo in fallos:
        print(f"    - {fallo['fichero']}: {fallo['error']}")
    return {
        "bucket": bucket, "prefijo": prefijo, "fecha": fecha, "origen": origen, "destino": destino,
        "claves": sorted(convertidos + omitidos),
        "convertidos": convertidos, "omitidos": omitidos, "fallos": fallos,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "ficheros", nargs="*",
        help="Nombres de PDF de la carpeta a convertir (por defecto, todos)",
    )
    parser.add_argument(
        "--claves", nargs="+",
        help="Claves de S3 de los PDF a convertir (alternativa a los nombres de fichero)",
    )
    parser.add_argument("--bucket", default=alm.BUCKET_POR_DEFECTO, help="Bucket de S3")
    parser.add_argument("--prefijo", default=alm.PREFIJO_POR_DEFECTO, help="Gestora (carpeta dentro de cada etapa)")
    parser.add_argument(
        "--fecha", type=alm.fecha_valida,
        help="Carpeta de fecha AAAAMMDD (por defecto, la más reciente en download/)",
    )
    parser.add_argument("--ocr", choices=MODOS_OCR, default="auto", help="Uso del OCR (por defecto auto)")
    parser.add_argument("--idioma", default="spa", help="Idioma del OCR para Tesseract (por defecto spa)")
    parser.add_argument(
        "--sobrescribir", action="store_true", help="Regenera los .md aunque estén al día"
    )
    args = parser.parse_args()
    if args.ficheros and args.claves:
        parser.error("indica nombres de fichero o --claves, no los dos")

    try:
        resumen = convertir_pdfs(
            args.bucket, args.prefijo, args.fecha, args.ficheros, args.ocr, args.idioma, args.sobrescribir,
            args.claves,
        )
    except alm.ErrorEtapa as e:
        print(f"[error] {e}")
        return 1
    return 1 if resumen["fallos"] else 0


if __name__ == "__main__":
    sys.exit(main())
