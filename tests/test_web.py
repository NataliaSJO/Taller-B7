import json
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from web import app, consultas


def peticion(ruta, metodo="GET"):
    return app.handler({"rawPath": ruta, "requestContext": {"http": {"method": metodo}}})


@pytest.fixture(autouse=True)
def entorno_limpio(monkeypatch):
    monkeypatch.delenv("API_URL", raising=False)
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    app._cache.update(momento=0.0, datos=None)
    yield
    app._cache.update(momento=0.0, datos=None)


class SesionFalsa:
    def __init__(self, *paginas):
        self.paginas = list(paginas)
        self.llamadas = []

    def get(self, url, **opciones):
        self.llamadas.append((url, opciones))
        pagina = self.paginas.pop(0)
        respuesta = requests.Response()
        respuesta.status_code = 200
        respuesta._content = json.dumps(pagina).encode()
        return respuesta


def pagina(fondos, total, desplazamiento=0):
    return dict(fondos=fondos, total=total, desplazamiento=desplazamiento, limite=500)


def test_configuracion(monkeypatch):
    assert consultas.configuracion() is None
    monkeypatch.setenv("API_URL", " https://api.example/ ")
    assert consultas.configuracion() == "https://api.example"
    monkeypatch.setenv("API_URL", "archivo.txt")
    with pytest.raises(ValueError):
        consultas.configuracion()


def test_lambda_sin_api_no_muestra_ejemplos(monkeypatch):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "web")
    assert peticion("/api/fondos")["statusCode"] == 503


def test_paginacion_conserva_documentos_con_mismo_isin_o_sin_isin():
    fondos = [dict(nombre_fichero=str(i), isin=isin, evidencias=[])
              for i, isin in enumerate(["ES0112611001", "ES0112611001", None])]
    sesion = SesionFalsa(pagina(fondos[:2], 3), pagina(fondos[2:], 3, 2))
    assert consultas.cargar_fondos("https://api.example/", sesion) == fondos
    assert [op["params"]["desplazamiento"] for _, op in sesion.llamadas] == [0, 2]
    assert all(url == "https://api.example/fondos" for url, _ in sesion.llamadas)
    assert sesion.llamadas[0][1]["params"]["incluir_evidencias"] == "true"
    assert sesion.llamadas[0][1]["timeout"] == (5, 75)


@pytest.mark.parametrize("paginas", [
    [pagina([], 1)],
    [pagina([], -1)],
    [pagina([], 0, 4)],
    [pagina([dict(nombre_fichero="a", evidencias=[])], 2), pagina([], 3, 1)],
    [pagina([dict(nombre_fichero="a", evidencias=[])], 2),
     pagina([dict(nombre_fichero="a", evidencias=[])], 2, 1)],
])
def test_respuestas_incompletas_no_se_aceptan(paginas):
    with pytest.raises(ValueError):
        consultas.cargar_fondos("https://api.example", SesionFalsa(*paginas))


def test_api_vacia():
    assert consultas.cargar_fondos("https://api.example", SesionFalsa(pagina([], 0))) == []


def test_api_anterior_consulta_detalles_sin_mezclar_documentos():
    fondos = [dict(nombre_fichero="a", isin="ES0112611001"),
              dict(nombre_fichero="b", isin="ES0112611001"),
              dict(nombre_fichero="c", isin=None)]
    detalle = dict(fondos[0], pdf_origen="download/a.pdf", modelo="mistral", evidencias=[
        dict(campo="isin", valor="ES0112611001", evidencia="ISIN ES0112611001", verificada=True)])
    sesion = SesionFalsa(pagina(fondos, 3), detalle)
    resultado = consultas.cargar_fondos("https://api.example", sesion)
    assert len(sesion.llamadas) == 2
    assert sesion.llamadas[1][0].endswith("/fondos/ES0112611001")
    assert resultado[0]["pdf_origen"] == "download/a.pdf"
    assert resultado[0]["evidencias"][0]["verificada"] is True
    for fondo in resultado[1:]:
        assert fondo["aviso_evidencias"]
        assert all(e["evidencia"] is None for e in fondo["evidencias"])


def test_api_anterior_no_mezcla_fechas():
    fondo = dict(nombre_fichero="a", isin="ES0112611001", fecha_documento="2026-01-01")
    detalle = dict(fondo, fecha_documento="2026-02-01", evidencias=[])
    resultado = consultas.cargar_fondos("https://api.example", SesionFalsa(pagina([fondo], 1), detalle))
    assert resultado[0]["fecha_documento"] == "2026-01-01"
    assert resultado[0]["aviso_evidencias"]


@pytest.mark.parametrize("error", [requests.Timeout("detalle privado"), requests.HTTPError("503 privado")])
def test_error_api_no_muestra_ejemplos_ni_cachea(monkeypatch, error):
    monkeypatch.setenv("API_URL", "https://api.example")

    def fallar(*args):
        raise error

    monkeypatch.setattr(consultas, "cargar_fondos", fallar)
    respuesta = peticion("/api/fondos")
    assert respuesta["statusCode"] == 503
    assert "privado" not in respuesta["body"]
    assert app._cache["datos"] is None


def test_sirve_la_pagina_y_rutas():
    respuesta = peticion("/")
    assert respuesta["statusCode"] == 200
    assert "api/fondos" in respuesta["body"]
    assert "connect-src 'self'" in respuesta["headers"]["Content-Security-Policy"]
    assert peticion("/no-existe")["statusCode"] == 404
    assert peticion("/", "POST")["statusCode"] == 405
    assert peticion("/salud")["body"] == "ok"


def test_ejemplos_locales_y_evidencias():
    respuesta = peticion("/api/fondos")
    assert respuesta["statusCode"] == 200
    datos = json.loads(respuesta["body"])
    assert datos["origen"] == "ejemplo"
    for fondo in datos["fondos"]:
        assert "json_original" not in fondo
        assert {e["clave"] for e in fondo["evidencias"]} == set(consultas.CAMPOS_KID)


def test_adaptacion_y_cache(monkeypatch):
    llamadas = []
    fondo = dict(nombre_fichero="a", evidencias=[
        dict(campo="isin", valor="ES0112611001", evidencia="ISIN ES0112611001", verificada=True),
        dict(campo="sri", valor=4, evidencia="riesgo 4", verificada=False),
        dict(campo="costes_salida_pct", valor=None, evidencia=None, verificada=None),
    ])

    def cargar(url, sesion=None):
        llamadas.append(url)
        return [fondo]

    monkeypatch.setenv("API_URL", "https://api.example")
    monkeypatch.setattr(consultas, "cargar_fondos", cargar)
    datos = json.loads(peticion("/api/fondos")["body"])
    assert datos["origen"] == "api"
    evidencias = datos["fondos"][0]["evidencias"]
    assert evidencias[0]["campo"] == "ISIN"
    assert evidencias[0]["clave"] == "isin"
    assert [e["verificada"] for e in evidencias] == [True, False, None]
    peticion("/api/fondos")
    assert len(llamadas) == 1
    app.datos_en_cache(ahora=app._cache["momento"] + app.CACHE_SEGUNDOS + 1)
    assert len(llamadas) == 2
