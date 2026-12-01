FROM public.ecr.aws/lambda/python:3.14

COPY database/cargar_extracciones.py database/app.py database/schema.sql ${LAMBDA_TASK_ROOT}/

CMD ["app.handler"]
