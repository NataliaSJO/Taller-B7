# Imagen Lambda de la web: sirve la página y los datos de la tabla fondos_kid de Aurora.
# Construir desde la raíz del repo: docker build -f web/Dockerfile .
# No es una etapa del pipeline: la Lambda se publica con una URL de función (terraform/web.tf).
FROM public.ecr.aws/lambda/python:3.14

COPY web/requirements.txt ${LAMBDA_TASK_ROOT}
RUN pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/requirements.txt --target "${LAMBDA_TASK_ROOT}"

COPY web/app.py web/consultas.py web/pagina.html web/datos_ejemplo.json ${LAMBDA_TASK_ROOT}/

CMD ["app.handler"]
