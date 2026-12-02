import json
import sys
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from api import app as api_app
from api import consultas

CONFIG = {"cluster_arn": "arn:cluster", "secret_arn": "arn:secreto", "database": "fondos", "region": "eu-west-3"}

FONDO = {
    "nombre_fichero": "azvalor-iberia-fi_datos_fundamentales",
    "fuente": "azvalor",
    "isin": "ES0112611001",
    "nombre_producto": "Azvalor Iberia FI",
    "nombre_clase": None,
    "gestora": "Azvalor Asset Management SGIIC",
    "fecha_documento": "2026-01-09",
    "fecha_procesamiento": "2026-12-01",
    "sri": 4,
    "periodo_mantenimiento_anios": 5.0,
    "gastos_corrientes_pct": 1.78,
    "costes_entrada_pct": 0.0,
    "costes_salida_pct": 0.0,
}


class RdsFalso:
    """Cliente rds-data que devuelve las respuestas en orden y guarda las llamadas."""

    def __init__(self, *filas_por_llamada, errores_antes=0, codigo="DatabaseResumingException"):
        self.respuestas = [{"formattedRecords": json.dumps(filas)} for filas in filas_por_llamada]
        self.errores_antes = errores_antes
        self.codigo = codigo
        self.llamadas = []

    def execute_statement(self, **peticion):
        self.llamadas.append(peticion)
        if self.errores_antes:
            self.errores_antes -= 1
            raise ClientError({"Error": {"Code": self.codigo}}, "ExecuteStatement")
        return self.respuestas.pop(0)


def cliente(rds) -> TestClient:
    bd = consultas.BaseDatos(CONFIG, rds)
    api_app.app.dependency_overrides[api_app.base_datos] = lambda: bd
    return TestClient(api_app.app)


@pytest.fixture(autouse=True)
def limpiar():
    yield
    api_app.app.dependency_overrides.clear()


def parametros(llamada) -> dict:
    return {p["name"]: next(iter(p["value"].values())) for p in llamada.get("parameters", [])}


def test_salud_no_toca_la_base_de_datos():
    rds = RdsFalso()
    respuesta = cliente(rds).get("/salud")
    assert respuesta.status_code == 200
    assert respuesta.json() == {"estado": "ok"}
    assert rds.llamadas == []


def test_lista_con_filtros_parametrizados():
    rds = RdsFalso([{**FONDO, "total": 1}])
    respuesta = cliente(rds).get("/fondos", params={
        "fuente": "AZVALOR", "buscar": "50%_x", "sri_min": 3, "gastos_max": 2, "orden": "gastos",
        "descendente": "true", "limite": 10,
    })
    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["total"] == 1 and cuerpo["limite"] == 10
    assert cuerpo["fondos"][0]["isin"] == "ES0112611001"
    assert "total" not in cuerpo["fondos"][0]
    assert respuesta.headers["Cache-Control"] == "public, max-age=60"

    llamada = rds.llamadas[0]
    assert llamada["formatRecordsAs"] == "JSON"
    assert "ORDER BY gastos_corrientes_pct DESC" in llamada["sql"]
    # Los valores del usuario van como parámetros, nunca dentro del SQL
    assert "50%" not in llamada["sql"] and "azvalor" not in llamada["sql"]
    assert parametros(llamada) == {
        "fuente": "azvalor", "buscar": "%50\\%\\_x%", "sri_min": 3, "gastos_max": 2.0,
        "limite": 10, "desplazamiento": 0,
    }


def test_lista_sin_filtros_no_tiene_where():
    rds = RdsFalso([])
    respuesta = cliente(rds).get("/fondos")
    assert respuesta.json() == {"total": 0, "limite": 100, "desplazamiento": 0, "fondos": []}
    assert "WHERE" not in rds.llamadas[0]["sql"]


def test_pagina_mas_alla_del_final_cuenta_el_total():
    rds = RdsFalso([], [{"total": 49}])
    respuesta = cliente(rds).get("/fondos", params={"desplazamiento": 100})
    assert respuesta.json()["total"] == 49
    assert len(rds.llamadas) == 2


@pytest.mark.parametrize("params", [
    {"orden": "1; DROP TABLE fondos_kid"},
    {"sri_min": 0},
    {"sri_min": 6, "sri_max": 2},
    {"limite": 501},
    {"isin": "no-es-un-isin"},
])
def test_parametros_invalidos_no_llegan_a_la_base_de_datos(params):
    rds = RdsFalso()
    assert cliente(rds).get("/fondos", params=params).status_code == 422
    assert rds.llamadas == []


def test_detalle_con_evidencias():
    original = {
        "datos": {"sri": 4, "sri_evidencia": "Hemos clasificado este producto en la clase de riesgo 4",
                  "isin_evidencia": "ISIN: ES0112611001"},
        "verificacion_evidencias": {"sri": True, "isin": False},
    }
    fila = {**FONDO, "modelo": "mistral.ministral-3-14b-instruct",
            "pdf_origen": "download/azvalor/20261201/x.pdf", "json_original": json.dumps(original)}
    rds = RdsFalso([fila])
    respuesta = cliente(rds).get("/fondos/es0112611001")
    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert "json_original" not in cuerpo
    evidencias = {e["campo"]: e for e in cuerpo["evidencias"]}
    assert evidencias["sri"] == {"campo": "sri", "valor": 4, "verificada": True,
                                 "evidencia": "Hemos clasificado este producto en la clase de riesgo 4"}
    assert evidencias["isin"]["verificada"] is False
    assert evidencias["gestora"]["verificada"] is None  # sin evidencia no hay nada que verificar
    assert parametros(rds.llamadas[0]) == {"isin": "ES0112611001"}


def test_detalle_inexistente_da_404():
    respuesta = cliente(RdsFalso([])).get("/fondos/ES0000000000")
    assert respuesta.status_code == 404


def test_gestoras_y_estadisticas():
    gestoras = [{"fuente": "azvalor", "gestora": "Azvalor", "documentos": 5, "isin_distintos": 5,
                 "sri_medio": 4.2, "gastos_corrientes_medios_pct": 1.6,
                 "ultima_fecha_documento": "2026-01-09", "ultima_descarga": "2026-12-01"}]
    assert cliente(RdsFalso(gestoras)).get("/gestoras").json() == gestoras

    totales = {"documentos": 4, "isin_distintos": 4, **{c: 4 for c in consultas.CAMPOS_ANEXO_A}, "nombre_clase": 1}
    por_sri = [{"sri": 4, "documentos": 3}, {"sri": None, "documentos": 1}]
    cuerpo = cliente(RdsFalso([totales], por_sri)).get("/estadisticas").json()
    assert cuerpo["documentos"] == 4
    assert cuerpo["completitud_pct"]["nombre_clase"] == 25.0
    assert cuerpo["completitud_pct"]["isin"] == 100.0
    assert cuerpo["por_sri"] == por_sri


def test_espera_a_que_aurora_despierte(monkeypatch):
    monkeypatch.setattr(consultas.time, "sleep", lambda _: None)
    rds = RdsFalso([], errores_antes=2)
    assert cliente(rds).get("/fondos").status_code == 200
    assert len(rds.llamadas) == 3


def test_error_de_aurora_da_503_sin_detalles_internos():
    rds = RdsFalso(errores_antes=1, codigo="AccessDeniedException")
    respuesta = cliente(rds).get("/gestoras")
    assert respuesta.status_code == 503
    assert respuesta.headers["Retry-After"] == "30"
    assert "AccessDenied" not in respuesta.text


def test_sin_configuracion_da_503(monkeypatch):
    monkeypatch.delenv("AURORA_CLUSTER_ARN", raising=False)
    monkeypatch.setattr(api_app, "_bd", None)
    respuesta = TestClient(api_app.app).get("/gestoras")
    assert respuesta.status_code == 503


def test_solo_get():
    assert cliente(RdsFalso()).post("/fondos").status_code == 405


def test_handler_lambda_con_evento_de_url_de_funcion():
    """El evento que envía una URL de función (formato 2.0) llega a FastAPI a través de Mangum."""
    evento = {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": "/salud",
        "rawQueryString": "",
        "headers": {"host": "abc.lambda-url.eu-west-3.on.aws"},
        "requestContext": {
            "http": {"method": "GET", "path": "/salud", "protocol": "HTTP/1.1", "sourceIp": "1.2.3.4",
                     "userAgent": "pytest"},
            "domainName": "abc.lambda-url.eu-west-3.on.aws",
            "requestId": "id", "stage": "$default",
        },
        "isBase64Encoded": False,
    }

    class Contexto:
        aws_request_id = "id"

    resultado = api_app.handler(evento, Contexto())
    assert resultado["statusCode"] == 200
    assert json.loads(resultado["body"]) == {"estado": "ok"}


def test_lista_normal_conserva_contrato():
    rds = RdsFalso([{**FONDO, "total": 1}])
    assert cliente(rds).get("/fondos").json()["fondos"] == [FONDO]
    assert "json_original" not in rds.llamadas[0]["sql"]


def test_web_usa_api_y_evidencias_del_documento(monkeypatch):
    from web import app as web_app

    filas = []
    for indice, isin in enumerate([FONDO["isin"], FONDO["isin"], None]):
        filas.append({**FONDO, "nombre_fichero": str(indice), "isin": isin, "total": 3,
                      "modelo": "mistral", "pdf_origen": f"download/{indice}.pdf",
                      "json_original": json.dumps({
                          "datos": {"sri_evidencia": f"riesgo del documento {indice}"},
                          "verificacion_evidencias": {"sri": indice != 1},
                      })})
    rds = RdsFalso(filas)
    monkeypatch.setenv("API_URL", "http://testserver")
    with cliente(rds) as sesion:
        class TransporteLocal:
            def get(self, url, *, params, timeout):
                # TestClient no necesita tiempos de espera: no abre conexiones HTTP.
                return sesion.get(url, params=params)

        datos = web_app.cargar_datos(TransporteLocal())
    assert datos["origen"] == "api"
    assert len(rds.llamadas) == 1
    assert "json_original::text" in rds.llamadas[0]["sql"]
    for indice, fondo in enumerate(datos["fondos"]):
        assert fondo["pdf_origen"] == f"download/{indice}.pdf"
        assert fondo["modelo"] == "mistral"
        assert "json_original" not in fondo
        evidencia = next(e for e in fondo["evidencias"] if e["clave"] == "sri")
        assert evidencia["evidencia"] == f"riesgo del documento {indice}"
        assert evidencia["verificada"] is (indice != 1)
    assert datos["fondos"][2]["isin"] is None
