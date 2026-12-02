import json
import sys
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from web import app, consultas


class RdsFalso:
    """Cliente rds-data que devuelve una respuesta fija y cuenta las llamadas."""

    def __init__(self, respuesta, errores_antes=0):
        self.respuesta = respuesta
        self.errores_antes = errores_antes
        self.llamadas = []

    def execute_statement(self, **parametros):
        self.llamadas.append(parametros)
        if self.errores_antes:
            self.errores_antes -= 1
            raise ClientError({"Error": {"Code": "DatabaseResumingException"}}, "ExecuteStatement")
        return self.respuesta


CONFIG = {"cluster_arn": "arn:cluster", "secret_arn": "arn:secreto", "database": "fondos", "region": "eu-west-3"}


def test_filas_decodifica_json_original():
    registros = [
        {"nombre_fichero": "a", "json_original": json.dumps({"datos": {"isin_evidencia": "ISIN X"}})},
        {"nombre_fichero": "b", "json_original": "no es json"},
        {"nombre_fichero": "c", "json_original": None},
    ]
    filas = consultas.filas({"formattedRecords": json.dumps(registros)})
    assert filas[0]["json_original"] == {"datos": {"isin_evidencia": "ISIN X"}}
    assert filas[1]["json_original"] == {}
    assert filas[2]["json_original"] == {}
    assert consultas.filas({}) == []


def test_cargar_fondos_consulta_solo_lectura(monkeypatch):
    monkeypatch.setattr(consultas, "ESPERA_DESPERTAR", 0)
    rds = RdsFalso({"formattedRecords": "[]"}, errores_antes=2)
    assert consultas.cargar_fondos(CONFIG, rds=rds) == []
    assert len(rds.llamadas) == 3  # dos reintentos mientras Aurora despierta
    llamada = rds.llamadas[-1]
    assert llamada["formatRecordsAs"] == "JSON"
    assert llamada["sql"].strip().upper().startswith("SELECT")


def test_otros_errores_no_se_reintentan():
    class RdsDenegado(RdsFalso):
        def execute_statement(self, **parametros):
            self.llamadas.append(parametros)
            raise ClientError({"Error": {"Code": "AccessDeniedException"}}, "ExecuteStatement")

    rds = RdsDenegado(None)
    with pytest.raises(ClientError):
        consultas.cargar_fondos(CONFIG, rds=rds)
    assert len(rds.llamadas) == 1


def test_configuracion_de_entorno(monkeypatch):
    monkeypatch.delenv("AURORA_CLUSTER_ARN", raising=False)
    monkeypatch.delenv("AURORA_SECRET_ARN", raising=False)
    assert consultas.configuracion() is None
    monkeypatch.setenv("AURORA_CLUSTER_ARN", "arn:cluster")
    monkeypatch.setenv("AURORA_SECRET_ARN", "arn:secreto")
    assert consultas.configuracion()["database"] == "fondos"


def test_evidencias_marca_lo_no_verificado():
    fondo = {
        "isin": "XX0000000011",
        "sri": 4,
        "gastos_corrientes_pct": None,
        "json_original": {
            "datos": {"isin_evidencia": "ISIN: XX0000000011", "sri_evidencia": "riesgo 4"},
            "verificacion_evidencias": {"isin": True, "sri": False},
        },
    }
    por_campo = {f["campo"]: f for f in consultas.evidencias(fondo)}
    assert len(por_campo) == len(consultas.CAMPOS_KID)
    assert por_campo["ISIN"]["verificada"] is True
    assert por_campo["ISIN"]["clave"] == "isin"
    assert por_campo["SRI (1-7)"]["verificada"] is False
    assert por_campo["Gastos corrientes (%)"]["verificada"] is None  # sin evidencia, nada que comprobar


def test_datos_de_ejemplo_tienen_las_columnas_de_la_consulta():
    columnas = {c.strip().split()[-1] for c in consultas.CONSULTA.split("SELECT")[1].split("FROM")[0].split(",")}
    for fondo in consultas.cargar_ejemplo():
        assert columnas <= set(fondo)
        assert fondo["isin"] is None or fondo["isin"].startswith("XX")  # nunca ISIN reales


# --- Lambda de la web ----------------------------------------------------------------------

def peticion(ruta, metodo="GET"):
    return app.handler({"rawPath": ruta, "requestContext": {"http": {"method": metodo}}})


@pytest.fixture(autouse=True)
def cache_vacia():
    app._cache.update(momento=0.0, datos=None)
    yield
    app._cache.update(momento=0.0, datos=None)


def test_sirve_la_pagina():
    r = peticion("/")
    assert r["statusCode"] == 200
    assert r["headers"]["Content-Type"].startswith("text/html")
    assert "api/fondos" in r["body"]
    assert "default-src 'none'" in r["headers"]["Content-Security-Policy"]


def test_api_sin_aurora_da_datos_de_ejemplo(monkeypatch):
    monkeypatch.delenv("AURORA_CLUSTER_ARN", raising=False)
    monkeypatch.delenv("AURORA_SECRET_ARN", raising=False)
    r = peticion("/api/fondos")
    assert r["statusCode"] == 200
    datos = json.loads(r["body"])
    assert datos["origen"] == "ejemplo"
    assert len(datos["fondos"]) == len(consultas.cargar_ejemplo())
    fondo = datos["fondos"][0]
    assert "json_original" not in fondo  # a la página solo le llegan las evidencias
    assert {e["clave"] for e in fondo["evidencias"]} == set(consultas.CAMPOS_KID)


def test_api_con_aurora_y_cache(monkeypatch):
    llamadas = []

    def cargar(config, rds=None):
        llamadas.append(config)
        return [{"nombre_fichero": "a", "isin": "ES0000000001", "fecha_documento": "2025-12-31",
                 "json_original": {"datos": {"isin_evidencia": "ISIN: ES0000000001"},
                                   "verificacion_evidencias": {"isin": True}}}]

    monkeypatch.setattr(app.consultas, "configuracion", lambda: CONFIG)
    monkeypatch.setattr(app.consultas, "cargar_fondos", cargar)
    datos = json.loads(peticion("/api/fondos")["body"])
    assert datos["origen"] == "aurora"
    assert datos["fondos"][0]["evidencias"][0]["verificada"] is True
    peticion("/api/fondos")
    assert len(llamadas) == 1  # la segunda visita reutiliza la consulta
    app.datos_en_cache(ahora=app._cache["momento"] + app.CACHE_SEGUNDOS + 1)
    assert len(llamadas) == 2  # pasado el tiempo de caché, se vuelve a consultar


def test_api_si_falla_aurora_no_muestra_el_detalle(monkeypatch):
    def fallar(config, rds=None):
        raise ClientError({"Error": {"Code": "AccessDeniedException", "Message": "arn secreto"}}, "ExecuteStatement")

    monkeypatch.setattr(app.consultas, "configuracion", lambda: CONFIG)
    monkeypatch.setattr(app.consultas, "cargar_fondos", fallar)
    r = peticion("/api/fondos")
    assert r["statusCode"] == 503
    assert "arn" not in r["body"]


def test_rutas_y_metodos_no_validos():
    assert peticion("/no-existe")["statusCode"] == 404
    assert peticion("/", "POST")["statusCode"] == 405
    assert peticion("/salud")["body"] == "ok"
