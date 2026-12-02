"""API HTTP de consulta de los KID (fase 5): FastAPI en una Lambda con URL de función.

Solo lectura y solo GET. La documentación interactiva (OpenAPI) está en /docs.

    GET /salud                 comprueba que la función responde (no toca la base de datos)
    GET /fondos                lista con filtros, orden y paginación
    GET /fondos/{isin}         detalle de un KID con la evidencia literal de cada campo
    GET /gestoras              resumen por gestora
    GET /estadisticas          totales, reparto por SRI y campos extraídos

En local, con credenciales de AWS y las salidas de Terraform aurora_cluster_arn y aurora_secret_arn:
    AURORA_CLUSTER_ARN=... AURORA_SECRET_ARN=... uvicorn api.app:app --reload
"""

from __future__ import annotations

import datetime
from enum import Enum
from typing import Annotated, Any

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from mangum import Mangum
from pydantic import BaseModel

from . import consultas

PATRON_ISIN = r"^[A-Za-z]{2}[A-Za-z0-9]{9}[0-9]$"

app = FastAPI(
    title="API de fondos (KID)",
    version="1.0.0",
    description=(
        "Datos extraídos con Amazon Bedrock de los Documentos de Datos Fundamentales (KID) de "
        "fondos de inversión. Solo lectura. Un campo es null cuando no aparece en el KID."
    ),
)


# --- Modelos de respuesta (documentan la API en /docs) --------------------------------------

class Orden(str, Enum):
    nombre = "nombre"
    gestora = "gestora"
    sri = "sri"
    gastos = "gastos"
    entrada = "entrada"
    salida = "salida"
    mantenimiento = "mantenimiento"
    fecha = "fecha"


class Fondo(BaseModel):
    nombre_fichero: str
    fuente: str | None = None
    isin: str | None = None
    nombre_producto: str | None = None
    nombre_clase: str | None = None
    gestora: str | None = None
    fecha_documento: datetime.date | None = None
    fecha_procesamiento: datetime.date | None = None
    sri: int | None = None
    periodo_mantenimiento_anios: float | None = None
    gastos_corrientes_pct: float | None = None
    costes_entrada_pct: float | None = None
    costes_salida_pct: float | None = None


class Evidencia(BaseModel):
    campo: str
    valor: Any = None
    evidencia: str | None = None
    verificada: bool | None = None


class FondoDetalle(Fondo):
    modelo: str | None = None
    pdf_origen: str | None = None
    evidencias: list[Evidencia]


class ListaFondos(BaseModel):
    total: int
    limite: int
    desplazamiento: int
    fondos: list[FondoDetalle | Fondo]


class Gestora(BaseModel):
    fuente: str | None = None
    gestora: str | None = None
    documentos: int
    isin_distintos: int
    sri_medio: float | None = None
    gastos_corrientes_medios_pct: float | None = None
    ultima_fecha_documento: datetime.date | None = None
    ultima_descarga: datetime.date | None = None


class ReparticionSri(BaseModel):
    sri: int | None = None
    documentos: int


class Estadisticas(BaseModel):
    documentos: int
    isin_distintos: int
    por_sri: list[ReparticionSri]
    completitud_pct: dict[str, float | None]


# --- Conexión y errores --------------------------------------------------------------------

_bd: consultas.BaseDatos | None = None


def base_datos() -> consultas.BaseDatos:
    """Cliente de la Data API, creado una vez por contenedor de Lambda. Las pruebas lo sustituyen."""
    global _bd
    if _bd is None:
        _bd = consultas.BaseDatos(consultas.configuracion())
    return _bd


BD = Annotated[consultas.BaseDatos, Depends(base_datos)]


@app.exception_handler(consultas.SinConfiguracion)
def _sin_configuracion(request: Request, error: consultas.SinConfiguracion) -> JSONResponse:
    print(f"ERROR de configuración: {error}")
    return JSONResponse(status_code=503, content={"detail": "La API no tiene configurada la base de datos."})


@app.exception_handler(ClientError)
@app.exception_handler(BotoCoreError)
def _error_aws(request: Request, error: Exception) -> JSONResponse:
    # El detalle se queda en los logs; al cliente le llega un mensaje claro sin datos internos
    print(f"ERROR al consultar Aurora: {error!r}")
    return JSONResponse(
        status_code=503,
        headers={"Retry-After": "30"},
        content={"detail": "No se ha podido leer la base de datos. Prueba de nuevo en unos segundos."},
    )


@app.middleware("http")
async def _cabeceras(request: Request, call_next):
    respuesta = await call_next(request)
    # Los datos cambian una vez al mes: cachear un minuto evita despertar Aurora en cada petición
    if respuesta.status_code == 200 and request.url.path not in ("/salud", "/docs", "/openapi.json"):
        respuesta.headers.setdefault("Cache-Control", "public, max-age=60")
    respuesta.headers["X-Content-Type-Options"] = "nosniff"
    return respuesta


# --- Rutas ---------------------------------------------------------------------------------

@app.get("/", include_in_schema=False)
def raiz() -> dict[str, Any]:
    return {
        "api": app.title,
        "version": app.version,
        "documentacion": "/docs",
        "rutas": ["/salud", "/fondos", "/fondos/{isin}", "/gestoras", "/estadisticas"],
    }


@app.get("/salud", summary="Comprueba que la API responde")
def salud() -> dict[str, str]:
    return {"estado": "ok"}


@app.get("/fondos", response_model=ListaFondos, summary="Lista los KID con filtros")
def listar_fondos(
    bd: BD,
    fuente: Annotated[str | None, Query(description="Web de origen: azvalor, cobas o bestinver", max_length=40)] = None,
    gestora: Annotated[str | None, Query(description="Texto contenido en el nombre de la gestora", max_length=100)] = None,
    isin: Annotated[str | None, Query(pattern=PATRON_ISIN)] = None,
    buscar: Annotated[str | None, Query(description="Texto en el producto, la clase o el ISIN", max_length=100)] = None,
    sri_min: Annotated[int | None, Query(ge=1, le=7)] = None,
    sri_max: Annotated[int | None, Query(ge=1, le=7)] = None,
    gastos_max: Annotated[float | None, Query(ge=0, description="Gastos corrientes máximos, en %")] = None,
    orden: Orden = Orden.nombre,
    descendente: bool = False,
    limite: Annotated[int, Query(ge=1, le=500)] = 100,
    desplazamiento: Annotated[int, Query(ge=0)] = 0,
    incluir_evidencias: Annotated[bool, Query(description="Incluye evidencias y origen de cada documento")] = False,
) -> dict[str, Any]:
    if sri_min is not None and sri_max is not None and sri_min > sri_max:
        raise HTTPException(status_code=422, detail="sri_min no puede ser mayor que sri_max")
    return consultas.listar_fondos(
        bd, fuente=fuente, gestora=gestora, isin=isin, buscar=buscar, sri_min=sri_min, sri_max=sri_max,
        gastos_max=gastos_max, orden=orden.value, descendente=descendente, limite=limite,
        desplazamiento=desplazamiento,
        incluir_evidencias=incluir_evidencias,
    )


@app.get(
    "/fondos/{isin}", response_model=FondoDetalle,
    summary="Detalle del KID más reciente de un ISIN, con la evidencia de cada campo",
    responses={404: {"description": "No hay ningún KID con ese ISIN"}},
)
def obtener_fondo(bd: BD, isin: Annotated[str, Path(pattern=PATRON_ISIN)]) -> dict[str, Any]:
    fondo = consultas.obtener_fondo(bd, isin)
    if fondo is None:
        raise HTTPException(status_code=404, detail=f"No hay ningún KID con ISIN {isin.upper()}")
    return fondo


@app.get("/gestoras", response_model=list[Gestora], summary="Resumen por gestora")
def gestoras(bd: BD) -> list[dict[str, Any]]:
    return consultas.resumen_gestoras(bd)


@app.get("/estadisticas", response_model=Estadisticas, summary="Totales, reparto por SRI y campos extraídos")
def estadisticas(bd: BD) -> dict[str, Any]:
    return consultas.estadisticas(bd)


# Punto de entrada de la Lambda: traduce el evento de la URL de función a una petición ASGI
handler = Mangum(app, lifespan="off")
