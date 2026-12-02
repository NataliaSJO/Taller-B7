# Imagen Lambda de la API (fase 5). Construir desde la raíz del repo: docker build -f api/Dockerfile .
# No es una etapa del pipeline: la Lambda se publica con una URL de función (terraform/api.tf).
FROM public.ecr.aws/lambda/python:3.14

COPY api/requirements.txt ${LAMBDA_TASK_ROOT}/requirements-api.txt
RUN pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/requirements-api.txt --target "${LAMBDA_TASK_ROOT}"

# Se copia como paquete (api/) para que las importaciones sean las mismas que en local y en las pruebas
COPY api/__init__.py api/app.py api/consultas.py ${LAMBDA_TASK_ROOT}/api/

CMD ["api.app.handler"]
