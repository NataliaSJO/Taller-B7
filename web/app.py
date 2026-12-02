"""Web de consulta de los KID extraídos (fase 6), servida por una Lambda con URL de función.

La Lambda solo se ejecuta cuando alguien abre la web, así que sin visitas no cuesta nada:
    GET /            -> la página (pagina.html), que pide los datos a /api/fondos
    GET /api/fondos  -> los KID de la tabla fondos_kid de Aurora, en JSON
    GET /salud       -> "ok", para comprobar que la función responde

En local, sin AWS, sirve datos de ejemplo inventados:
    python web/app.py                     # http://localhost:8080

Con los datos reales (credenciales de AWS y las salidas de Terraform aurora_cluster_arn y
aurora_secret_arn):
    AURORA_CLUSTER_ARN=... AURORA_SECRET_ARN=... python web/app.py
"""

import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

# La carpeta de la app en el path, para ejecutarla desde la raíz del repo o desde la Lambda
sys.path.insert(0, str(Path(__file__).resolve().parent))
import consultas

PAGINA = Path(__file__).with_name("pagina.html")

# Mientras la Lambda sigue caliente, reutiliza la consulta: Aurora se pausa sin uso y tarda en despertar
CACHE_SEGUNDOS = 300
_cache: dict[str, Any] = {"momento": 0.0, "datos": None}

# La página no carga nada de fuera: todo el código va dentro del HTML
CABECERAS_SEGURIDAD = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "connect-src 'self'; img-src data:; base-uri 'none'; form-action 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def preparar(fondo: dict[str, Any]) -> dict[str, Any]:
    """Un KID tal como lo usa la página: sus columnas y las evidencias, sin el JSON completo."""
    resultado = {clave: valor for clave, valor in fondo.items() if clave != "json_original"}
    resultado["evidencias"] = consultas.evidencias(fondo)
    return resultado


def cargar_datos(rds=None) -> dict[str, Any]:
    """Los KID de Aurora o, si faltan las variables de conexión, los de ejemplo."""
    config = consultas.configuracion()
    if config:
        fondos, origen = consultas.cargar_fondos(config, rds), "aurora"
    else:
        fondos, origen = consultas.cargar_ejemplo(), "ejemplo"
    return {"origen": origen, "fondos": [preparar(fondo) for fondo in fondos]}


def datos_en_cache(ahora: float | None = None) -> dict[str, Any]:
    ahora = time.time() if ahora is None else ahora
    if _cache["datos"] is None or ahora - _cache["momento"] > CACHE_SEGUNDOS:
        _cache["datos"] = cargar_datos()
        _cache["momento"] = ahora
    return _cache["datos"]


def respuesta(estado: int, cuerpo: str, tipo: str, cache: str = "no-store") -> dict[str, Any]:
    return {
        "statusCode": estado,
        "headers": {"Content-Type": tipo, "Cache-Control": cache, **CABECERAS_SEGURIDAD},
        "body": cuerpo,
    }


def json_respuesta(estado: int, datos: Any, cache: str = "no-store") -> dict[str, Any]:
    return respuesta(estado, json.dumps(datos, ensure_ascii=False, default=str),
                     "application/json; charset=utf-8", cache)


def handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    """Handler de la Lambda (evento de URL de función, formato 2.0)."""
    ruta = event.get("rawPath") or "/"
    metodo = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    if metodo != "GET":
        return json_respuesta(405, {"error": "solo se admite GET"})
    if ruta == "/":
        return respuesta(200, PAGINA.read_text(encoding="utf-8"), "text/html; charset=utf-8", "max-age=300")
    if ruta == "/api/fondos":
        try:
            return json_respuesta(200, datos_en_cache(), "max-age=60")
        except Exception as error:  # se registra el detalle y a la página le llega un mensaje claro
            print(f"ERROR al leer la base de datos: {error!r}")
            return json_respuesta(503, {"error": "No se ha podido leer la base de datos. Prueba de nuevo en unos segundos."})
    if ruta == "/salud":
        return respuesta(200, "ok", "text/plain; charset=utf-8")
    return json_respuesta(404, {"error": f"no existe {ruta}"})


class _Manejador(BaseHTTPRequestHandler):
    """Servidor local que traduce cada petición a un evento de URL de función."""

    def do_GET(self):
        resultado = handler({"rawPath": self.path.split("?")[0], "requestContext": {"http": {"method": "GET"}}})
        cuerpo = resultado["body"].encode("utf-8")
        self.send_response(resultado["statusCode"])
        for nombre, valor in resultado["headers"].items():
            self.send_header(nombre, valor)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)


if __name__ == "__main__":
    puerto = int(os.environ.get("PUERTO", "8080"))
    print(f"Web en http://localhost:{puerto} ({'Aurora' if consultas.configuracion() else 'datos de ejemplo'})")
    ThreadingHTTPServer(("127.0.0.1", puerto), _Manejador).serve_forever()
