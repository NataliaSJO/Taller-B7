"""Extracción de datos estructurados de un KID a partir de su versión en Markdown.

Lee el Markdown de  s3://<bucket>/markdown/<prefijo>/<AAAAMMDD>/<slug>_datos_fundamentales.md
(generado con `pdf_markdown/pdf_a_markdown.py`) y guarda el JSON en
                    s3://<bucket>/extraction/<prefijo>/<AAAAMMDD>/<slug>_datos_fundamentales.json

Uso:
    python extractor_kid.py                               # todos los KID, última fecha
    python extractor_kid.py bestinver-renta bestvalue     # KID de esos fondos (slugs)
    python extractor_kid.py --todos                       # todos los KID de la carpeta
    python extractor_kid.py --fecha 20261119              # una fecha concreta
    python extractor_kid.py --claves markdown/bestinver/20261119/bestinfond_datos_fundamentales.md
    python extractor_kid.py --sobrescribir                # vuelve a llamar al modelo aunque estén al día

Un JSON se reutiliza, sin llamar al modelo, si se generó a partir del mismo Markdown (SHA-256),
con el mismo modelo y con la misma versión de la extracción (huella de este código).
"""

import argparse
import json
import os
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Optional

from langchain_aws import ChatBedrockConverse
from pydantic import BaseModel, ConfigDict, Field

# Raíz del repo en el path para poder importar el paquete común al ejecutar el script directamente
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import almacenamiento_s3 as alm
from structured_output.preparacion import texto_para_extraccion

# En Lambda los define Terraform (variables modelo y region)
MODELO = os.environ.get("MODELO_BEDROCK", "mistral.ministral-3-14b-instruct")
# Puede ser distinta de la región donde viven S3 y las Lambdas. Esto permite mantener
# el pipeline en París y llamar al modelo Ministral disponible en Irlanda.
REGION_BEDROCK = os.environ.get("BEDROCK_REGION", os.environ.get("AWS_REGION", "eu-west-3"))
TIPO_KID = "datos_fundamentales"
# Si cambia este código (prompt, esquema o recorte), los JSON existentes se regeneran solos
VERSION_EXTRACCION = alm.huella_codigo([Path(__file__), Path(__file__).with_name("preparacion.py")])
# Un KID ocupa unos 500 tokens de salida; el tope evita pagar respuestas que no terminan
MAX_TOKENS = 3000


DESCRIPCION_EVIDENCIA = (
    "Fragmento LITERAL del documento del que se ha extraído el campo anterior, "
    "copiado exactamente como aparece en el texto (mismas palabras, números y signos, "
    "sin traducir, resumir ni corregir). Breve: la frase o línea mínima que contiene el dato. "
    "Vacío (null) si el campo no aparece en el documento."
)


def evidencia(campo: str) -> Optional[str]:
    """Campo de evidencia asociado a otro campo extraído."""
    return Field(None, description=f"Evidencia de '{campo}'. {DESCRIPCION_EVIDENCIA}")


def exigir_todos(esquema: dict) -> None:
    """Obliga al modelo a responder todos los campos: si no son obligatorios, se los salta."""
    esquema["required"] = list(esquema["properties"])


# Todos los campos admiten null: si no, el modelo tendría que inventarse los que faltan (Anexo A).
class DatosKID(BaseModel):
    """Datos fundamentales de un fondo de inversión, cada uno con su evidencia literal."""

    model_config = ConfigDict(json_schema_extra=exigir_todos)

    isin: Optional[str] = Field(
        None,
        description="Código ISIN de la clase (12 caracteres)",
        pattern=r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$",
    )
    isin_evidencia: Optional[str] = evidencia("isin")

    nombre_producto: Optional[str] = Field(None, description="Nombre del fondo tal y como aparece en el KID")
    nombre_producto_evidencia: Optional[str] = evidencia("nombre_producto")

    nombre_clase: Optional[str] = Field(
        None, description="Clase o serie del fondo (p. ej. «Clase C», «P Acc EUR»)"
    )
    nombre_clase_evidencia: Optional[str] = evidencia("nombre_clase")

    gestora: Optional[str] = Field(None, description="Productor del PRIIP / sociedad gestora")
    gestora_evidencia: Optional[str] = evidencia("gestora")

    fecha_documento: Optional[date] = Field(
        None, description="Fecha de validez del KID (formato AAAA-MM-DD)"
    )
    fecha_documento_evidencia: Optional[str] = evidencia("fecha_documento")

    sri: Optional[int] = Field(None, ge=1, le=7, description="Indicador resumido de riesgo (SRI), de 1 a 7")
    sri_evidencia: Optional[str] = evidencia("sri")

    periodo_mantenimiento_anios: Optional[float] = Field(
        None, description="Período de mantenimiento recomendado, en años"
    )
    periodo_mantenimiento_anios_evidencia: Optional[str] = evidencia("periodo_mantenimiento_anios")

    gastos_corrientes_pct: Optional[float] = Field(
        None,
        description=(
            "Comisiones de gestión y otros costes administrativos o de funcionamiento, "
            "en % anual (p. ej. 1.78 para un 1,78 %). Solo el porcentaje de esa fila, sin sumarle los costes "
            "de operación ni otros"
        ),
    )
    gastos_corrientes_pct_evidencia: Optional[str] = evidencia("gastos_corrientes_pct")

    costes_entrada_pct: Optional[float] = Field(
        None, description="Costes de entrada, en % (p. ej. 0 si no se cobran)"
    )
    costes_entrada_pct_evidencia: Optional[str] = evidencia("costes_entrada_pct")

    costes_salida_pct: Optional[float] = Field(
        None, description="Costes de salida, en % (p. ej. 0 si no se cobran)"
    )
    costes_salida_pct_evidencia: Optional[str] = evidencia("costes_salida_pct")


def normalizar(texto: str) -> str:
    """Deja solo letras, números y los signos «%», «,» y «.» para comparar fragmentos con el documento.

    El OCR y las tablas en Markdown parten palabras y frases con espacios, marcas, separadores
    de celda o etiquetas (p. ej. «adqui ~~r~~ i ~~r~~», «funcionamiento<br>1,8 %», «Costes: 0 %»).
    Se conservan los signos de los importes para no confundir 1,8 % con 18.
    """
    texto = unicodedata.normalize("NFKC", texto)
    texto = re.sub(r"</?[a-zA-Z][^<>]{0,30}>", "", texto)
    return re.sub(r"[^\w%,.]+|_", "", texto).lower()


def verificar_evidencias(datos: DatosKID, texto: str) -> dict[str, bool]:
    """Comprueba, para cada campo *_evidencia, si el fragmento aparece en el texto del documento."""
    texto_norm = normalizar(texto)
    resultado = {}
    for nombre, valor in datos.model_dump().items():
        if nombre.endswith("_evidencia") and valor:
            resultado[nombre.removesuffix("_evidencia")] = normalizar(valor) in texto_norm
    return resultado


def descripcion_campos() -> str:
    """Campos y su significado. Bedrock impone la forma del JSON, pero no siempre se la enseña al modelo."""
    return "\n".join(f"- {nombre}: {campo.description}" for nombre, campo in DatosKID.model_fields.items())


def extraer(model_with_structure, texto: str) -> DatosKID:
    texto = texto_para_extraccion(texto)
    return model_with_structure.invoke(
        "Devuelve un JSON con exactamente estos campos (null si no aparece). Los números, con punto decimal y sin "
        f"el símbolo %; las fechas, AAAA-MM-DD:\n{descripcion_campos()}\n\n"
        "Extrae los datos de este documento KID (en formato Markdown). Para cada campo, rellena también su campo "
        "'_evidencia' con el fragmento copiado literalmente del texto (sin la marca Markdown) de donde sale el dato. "
        "Si un dato no aparece en el documento, deja null el campo y su evidencia: no lo deduzcas ni lo inventes.\n\n"
        f"{texto}"
    )


def extraer_kids(
    bucket: str = alm.BUCKET_POR_DEFECTO,
    prefijo: str = alm.PREFIJO_POR_DEFECTO,
    fecha: str | None = None,
    fondos: list[str] | None = None,
    todos: bool = False,
    claves: list[str] | None = None,
    sobrescribir: bool = False,
) -> dict:
    """Extrae los datos de los KID en Markdown de markdown/<prefijo>/<fecha>/ y sube los JSON a extraction/.

    `fecha` por defecto es la más reciente en markdown/. Se procesan los KID de los `fondos`
    indicados (slugs), con `todos` o sin indicar nada todos los de la carpeta o, con
    `claves`, los KID de esa lista de claves de S3 (la salida de la etapa 2; los .md que no son
    KID, como las fichas, se ignoran). `claves` no se puede combinar con `fondos` ni `todos`.
    Los JSON al día (mismo Markdown, modelo y versión) se reutilizan sin llamar al modelo,
    salvo con `sobrescribir`. Devuelve un resumen con los JSON listos en `claves` (extraídos y
    reutilizados), que es el evento de entrada de la etapa 4 (carga en Aurora), y los fallos.
    """
    if claves is not None and (fondos or todos):
        raise ValueError("indica 'claves' o 'fondos'/'todos', no los dos")

    s3 = alm.conectar(bucket)
    fecha = alm.resolver_fecha(s3, bucket, alm.CARPETA_MARKDOWN, prefijo, fecha)
    origen = alm.carpeta(alm.CARPETA_MARKDOWN, prefijo, fecha)
    destino = alm.carpeta(alm.CARPETA_EXTRACCION, prefijo, fecha)
    print(f"Origen:  s3://{bucket}/{origen}/")
    print(f"Destino: s3://{bucket}/{destino}/\n")

    if claves is not None:
        claves_md = []
        for clave in claves:
            ruta = PurePosixPath(clave)
            if str(ruta.parent) != origen:
                print(f"AVISO: '{clave}' no está en s3://{bucket}/{origen}/, se ignora")
            elif ruta.suffix == ".md" and ruta.stem.endswith(f"_{TIPO_KID}"):
                claves_md.append(clave)
        print(f"{len(claves_md)} KID entre las {len(claves)} claves recibidas.\n")
    elif todos or not fondos:
        claves_md = [c for c in alm.listar_claves(s3, bucket, origen, ".md")
                     if PurePosixPath(c).stem.endswith(f"_{TIPO_KID}")]
    else:
        claves_md = [f"{origen}/{slug}_{TIPO_KID}.md" for slug in fondos]
    if not claves_md:
        raise alm.ErrorEtapa(
            f"no se ha encontrado ningún KID en Markdown en s3://{bucket}/{origen}/. "
            "Genéralo antes con: python pdf_markdown/pdf_a_markdown.py"
        )

    model = ChatBedrockConverse(
        model=MODELO, region_name=REGION_BEDROCK, temperature=0, max_tokens=MAX_TOKENS
    )
    model_with_structure = model.with_structured_output(DatosKID, method="json_schema")

    extraidos, omitidos, fallos = [], [], []
    for i, clave_md in enumerate(claves_md, 1):
        nombre = PurePosixPath(clave_md).name
        clave_json = f"{destino}/{PurePosixPath(clave_md).stem}.json"
        print(f"[{i}/{len(claves_md)}] {nombre} -> s3://{bucket}/{clave_json}")
        try:
            if not alm.existe(s3, bucket, clave_md):
                raise FileNotFoundError(f"no existe s3://{bucket}/{clave_md}")
            contenido = alm.leer(s3, bucket, clave_md)
            huellas = {"md-sha256": alm.sha256(contenido), "modelo": MODELO, "version-extraccion": VERSION_EXTRACCION}
            if not sobrescribir and alm.al_dia(s3, bucket, clave_json, huellas):
                print("    el JSON está al día, no se llama al modelo")
                omitidos.append(clave_json)
                continue
            texto = contenido.decode("utf-8")
            datos = extraer(model_with_structure, texto)
            verificacion = verificar_evidencias(datos, texto)
            resultado = {
                "markdown_origen": clave_md,
                "modelo": MODELO,
                "datos": datos.model_dump(mode="json"),
                "verificacion_evidencias": verificacion,
            }
            alm.escribir(
                s3, bucket, clave_json,
                json.dumps(resultado, ensure_ascii=False, indent=2).encode("utf-8"),
                "application/json; charset=utf-8",
                {"markdown-origen": clave_md, **huellas},
            )
            print(f"    {datos.nombre_producto} ({datos.isin}), SRI {datos.sri}")
            for campo, encontrada in verificacion.items():
                print(f"      {'OK   ' if encontrada else 'FALLO'} evidencia de {campo}")
            extraidos.append(clave_json)
        except Exception as error:  # un KID que falle no debe parar el resto
            print(f"    ERROR: {error}")
            fallos.append({"fichero": nombre, "error": str(error)})

    print("\nResumen:")
    print(f"  Extraídos y subidos: {len(extraidos)}")
    print(f"  Omitidos (al día): {len(omitidos)}")
    print(f"  Fallos: {len(fallos)}")
    for fallo in fallos:
        print(f"    - {fallo['fichero']}: {fallo['error']}")
    return {
        "bucket": bucket, "prefijo": prefijo, "fecha": fecha, "origen": origen, "destino": destino,
        "claves": sorted(extraidos + omitidos), "extraidos": extraidos, "omitidos": omitidos, "fallos": fallos,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("fondos", nargs="*", help="Slugs de los fondos (por defecto, todos)")
    parser.add_argument("--todos", action="store_true", help="Procesa todos los KID de la carpeta")
    parser.add_argument(
        "--claves", nargs="+",
        help="Claves de S3 de los Markdown a procesar (solo se usan los KID)",
    )
    parser.add_argument("--bucket", default=alm.BUCKET_POR_DEFECTO, help="Bucket de S3")
    parser.add_argument("--prefijo", default=alm.PREFIJO_POR_DEFECTO, help="Gestora (carpeta dentro de cada etapa)")
    parser.add_argument(
        "--fecha", type=alm.fecha_valida,
        help="Carpeta de fecha AAAAMMDD (por defecto, la más reciente en markdown/)",
    )
    parser.add_argument(
        "--sobrescribir", action="store_true", help="Vuelve a llamar al modelo aunque el JSON esté al día"
    )
    args = parser.parse_args()
    if args.claves and (args.fondos or args.todos):
        parser.error("indica --claves o fondos/--todos, no los dos")

    try:
        resumen = extraer_kids(
            args.bucket, args.prefijo, args.fecha, args.fondos, args.todos, args.claves, args.sobrescribir
        )
    except alm.ErrorEtapa as e:
        print(f"[error] {e}")
        return 1
    return 1 if resumen["fallos"] else 0


if __name__ == "__main__":
    sys.exit(main())
