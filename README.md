# Taller B7: del KID al dashboard en AWS

Pipeline que captura los KID (documentos de datos fundamentales) de fondos de inversión, extrae sus datos con un modelo de Amazon Bedrock, los carga en Aurora PostgreSQL y los sirve con una API HTTP.

Parte del [repositorio de referencia del curso](https://github.com/Ardark27/pipeline-fondos), que solo cubre Bestinver, y lo amplía a varias gestoras.

**Para empezar a trabajar:** [docs/PUESTA_EN_MARCHA.md](docs/PUESTA_EN_MARCHA.md) (accesos, permisos y flujo de equipo).

## Estado

| Fase del enunciado | Estado | Dónde |
|---|---|---|
| 1. Captura | Completa: 49 KID de 3 gestoras, descargados en AWS | `webscrapper/` |
| 2. Almacenamiento en S3 | Desplegado y con los PDF | `terraform/s3.tf` |
| 3. Extracción con IA | Completa: los 49 KID extraídos con Bedrock (salida estructurada) y cargados en Aurora | `pdf_markdown/`, `structured_output/` |
| 4. PostgreSQL | Aurora Serverless v2; etapa 4 de la Step Function, carga sin duplicados | `database/`, `terraform/database.tf` |
| 5. API | FastAPI en Lambda con URL pública, solo lectura; documentación en `/docs` | `api/`, `terraform/api.tf` |
| 6. Aplicación web | Lambda con URL pública que sirve la página y consulta la API; solo se ejecuta con visitas | `web/`, `terraform/web.tf` |
| 7. Terraform y GitHub Actions | Cubre las fases 1 a 6; cada merge en `main` despliega | `terraform/`, `.github/workflows/` |

## Arquitectura

```
EventBridge Scheduler (mensual, una ejecución por gestora)
        │
        ▼
Step Functions: Descarga ──> Markdown (un PDF por invocación) ──> Extracción (Bedrock) ──> Carga
                   │             │                                    │                    │
                   ▼             ▼                                    ▼                    ▼
S3:            download/      markdown/                          extraction/      Aurora PostgreSQL
                                                                                           │
                                                              API: Lambda + URL de función (FastAPI)
```

Cada etapa es una Lambda con imagen Docker y devuelve un resumen (`bucket`, `prefijo`, `fecha`,
`claves`, `fallos`) que es el evento de la siguiente. La API no es una etapa: responde a peticiones.

Dentro de cada carpeta de S3 la ruta es `<gestora>/<AAAAMMDD>/<slug>_<tipo>`.

## Gestoras

| Gestora | KID (1/12/2026) | Automática | Particularidad |
|---|---|---|---|
| Azvalor | 5 | Sí | El nombre del PDF lleva la fecha: la URL se lee del HTML |
| Cobas | 22 | Sí | Un KID por clase; el nombre del PDF se repite entre clases |
| Bestinver | 22 | No | Su `robots.txt` excluye los PDF (`Disallow: /*.pdf$`) |

Azvalor y Cobas suman 27 documentos de 2 fuentes; el enunciado pide 15 de 2.

**Bestinver** es una de las fuentes del enunciado, pero su `robots.txt` excluye los PDF. Por eso se lanza solo a mano, con un segundo de pausa y únicamente para los KID. No está en `gestoras_programadas` (`terraform/variables.tf`). Quedan fuera las subfichas de `otros/` y `sicav-luxemburguesas/`.

Para añadir otra gestora: crear `webscrapper/gestora_<nombre>.py` con `listar_fondos` y `leer_documentos`, registrarla en `GESTORAS` (`webscrapper/descargar_kids.py`) y añadir una prueba.

## Base de datos

Una tabla, `fondos_kid` ([database/schema.sql](database/schema.sql)): una fila por documento con los
campos del Anexo A, la trazabilidad (rutas del PDF, el Markdown y el JSON en S3, fecha de descarga y
modelo) y el JSON completo de la extracción en `json_original`.

| Decisión | Motivo |
|---|---|
| Clave primaria `nombre_fichero` e `INSERT ... ON CONFLICT DO UPDATE` | Procesar dos veces un documento actualiza su fila en vez de duplicarla |
| Solo se sobrescribe con una descarga igual o más reciente | Recargar el histórico no pisa datos nuevos con antiguos |
| Validación antes de cargar: SRI entre 1 y 7, números finitos, fecha del KID entre 2018 y la descarga | Un error de extracción queda en NULL con un aviso, no como dato falso |
| RDS Data API | Ni la Lambda ni la API necesitan VPC ni contraseñas; la credencial está en Secrets Manager |
| Aurora Serverless v2 con pausa automática (0 ACU) | Sin consultas no cuesta cómputo; despertar tarda unos segundos y el código lo reintenta |

## API

Lambda con URL de función que ejecuta FastAPI (con Mangum) y consulta Aurora con la RDS Data API.
Solo admite GET; la URL sale de `terraform output url_api` y la documentación interactiva está en `<url>/docs`.

| Ruta | Devuelve |
|---|---|
| `GET /fondos` | KID con filtros `fuente`, `gestora`, `isin`, `buscar`, `sri_min`, `sri_max`, `gastos_max`; `orden` (`nombre`, `gestora`, `sri`, `gastos`, `entrada`, `salida`, `mantenimiento`, `fecha`), `descendente`, `limite` (≤ 500) y `desplazamiento`; `incluir_evidencias=true` añade evidencias, modelo y PDF de cada documento |
| `GET /fondos/{isin}` | KID más reciente del ISIN, con la frase literal de la que sale cada campo y si se encontró en el texto |
| `GET /gestoras` | Por gestora: documentos, ISIN distintos, SRI medio, gastos corrientes medios y últimas fechas |
| `GET /estadisticas` | Totales, reparto por SRI y porcentaje de KID en que se extrajo cada campo del Anexo A |
| `GET /salud` | `{"estado": "ok"}` sin tocar la base de datos |

```bash
curl "$URL_API/fondos?fuente=cobas&sri_max=4&orden=gastos"
curl "$URL_API/fondos/<ISIN>"
```

| Decisión | Motivo |
|---|---|
| Lambda con URL de función, no API Gateway ni ECS | Sin peticiones no cuesta nada y no hay límite de 29 s mientras Aurora despierta |
| Data API en vez de conexión por VPC | La Lambda no necesita estar en la VPC ni manejar contraseñas; el rol solo puede `rds-data:ExecuteStatement` |
| Valores del usuario siempre como parámetros; orden elegido de una lista cerrada | Evita inyección SQL |
| Reintentos ante `DatabaseResumingException` y 503 con `Retry-After` si falla | Aurora se pausa sin uso y tarda unos segundos en despertar |
| `Cache-Control: max-age=60` | Los datos cambian una vez al mes |

Limitación: la consulta usa el secreto maestro de Aurora (el único que existe). El código solo lanza `SELECT`, pero un usuario de solo lectura en PostgreSQL sería la defensa en profundidad.

## Web conectada a la API

La web consulta `API_URL/fondos?incluir_evidencias=true` desde su servidor y recorre todas las
páginas. El navegador usa `/api/fondos` de la propia web; no necesita configurar CORS.
Conserva las evidencias de cada documento, incluso cuando falta el ISIN o varios documentos
comparten uno. Las respuestas se reutilizan durante cinco minutos.

Terraform configura `API_URL` con la URL de la Lambda API. La web no necesita permisos de
Aurora ni acceso al secreto de la base de datos. La opción `incluir_evidencias` evita una
consulta adicional por fondo. Con la API anterior, la web obtiene las evidencias mediante
`/fondos/{isin}` y comprueba el documento y sus fechas antes de incorporarlas. Si no hay
detalle del mismo documento, muestra los datos disponibles y avisa en la ficha.

Para usar una API ya desplegada desde la web local (sin credenciales AWS):

```powershell
$env:API_URL = "<URL obtenida de terraform output -raw url_api>"
python web/app.py
```

También se puede usar `http://127.0.0.1:8000` con la API local arrancada en otra terminal.
Sin `API_URL`, solo en local, se muestran datos de ejemplo señalizados. En Lambda, la falta
de URL o un error de la API produce un error; nunca se sustituye por ejemplos.

## Uso en local

```powershell
python -m venv venv
venv\Scripts\activate                 # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt

pytest
ruff check .
python webscrapper/descargar_kids.py azvalor --listar      # no necesita AWS
python web/app.py                                          # web en localhost:8080; sin AWS, datos de ejemplo

aws login                                                  # credenciales temporales
$env:BUCKET_DATOS = "taller-b7-fondos-datos-<id de cuenta>"
python webscrapper/descargar_kids.py azvalor
python pdf_markdown/pdf_a_markdown.py --prefijo azvalor
python structured_output/extractor_kid.py --prefijo azvalor
$env:AURORA_CLUSTER_ARN = "<terraform output aurora_cluster_arn>"
$env:AURORA_SECRET_ARN  = "<terraform output aurora_secret_arn>"
python database/cargar_extracciones.py                     # carga todo extraction/
uvicorn api.app:app --reload                               # API en localhost:8000/docs
```

## Decisiones

La conversión contrasta las reparaciones del Markdown con las líneas del PDF (incluido
el texto recuperado por OCR): reúne palabras partidas entre celdas, limpia marcas y
recoloca las frases de comisión de salida de Cobas sin cambiar sus importes ni excepciones.
Los ISIN fragmentados solo se unen si aparecen en el PDF y su dígito de control es válido.
El Markdown completo se guarda en S3; la extracción omite el anexo histórico de Cobas
cuando reconoce su cabecera después de «Otros datos de interés».

Para verificar un corpus local sin AWS ni llamadas a IA:

```powershell
python -m pdf_markdown.auditar_corpus .cache/corpus/download .cache/auditoria
```

El informe `.cache/auditoria/informe.json` comprueba la conservación de caracteres
(sin marcas ni separadores), los ISIN y que una segunda normalización no cambie el
resultado. Los documentos y la caché de OCR no se versionan. El recorte reduce caracteres
de entrada, pero no equivale por sí solo a un porcentaje de ahorro en tokens o dinero.

Las etapas 2 y 3 no repiten trabajo: cada Markdown guarda en sus metadatos de S3 el SHA-256 del
PDF y la versión de la conversión, y cada JSON el SHA-256 del Markdown, el modelo y la versión
de la extracción. La versión es una huella del propio código, así que un cambio en la conversión
o en el prompt regenera solo lo afectado sin tocar nada más; `sobrescribir` fuerza la repetición.
La evidencia de cada dato se busca ignorando espacios, marcas y separadores de tabla.

| Decisión | Motivo |
|---|---|
| Un fichero por gestora | Varias personas trabajan a la vez sin conflictos y una web que cambia no afecta a las demás |
| Fallar si no se encuentra ningún documento | Detecta que una web ha cambiado en vez de terminar sin datos |
| URL, fecha y SHA-256 en los metadatos de cada PDF | El enunciado pide saber de dónde viene y cuándo se descargó; el hash permite detectar cambios |
| User-Agent identificable y pausa entre peticiones | Scraping responsable |
| Reintentos solo ante errores temporales (429 y 5xx) | Un 403 o un 418 es una negativa de la web y no se insiste |
| Rechazar los PDF incompletos | Un documento cortado daría datos erróneos en la extracción |
| Salida estructurada con esquema JSON (Pydantic) y evidencia literal de cada campo | Lo exige el enunciado; la evidencia ayuda a detectar datos inventados |
| OIDC entre GitHub y AWS | No hay claves de AWS guardadas en GitHub |
| `terraform/bootstrap` separado | Un merge no puede ampliar los permisos del propio despliegue |

## Despliegue

Cada merge en `main` construye las imágenes que hayan cambiado (etapas, API y web) y ejecuta `terraform apply`. Las URL de la entrega salen de `terraform output url_api` y `terraform output url_web`. Mientras no se configure AWS, el despliegue se omite sin fallar. La configuración inicial está en [docs/PUESTA_EN_MARCHA.md](docs/PUESTA_EN_MARCHA.md).
