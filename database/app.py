"""Handler de la cuarta etapa: carga en Aurora los JSON producidos por Bedrock."""

import os
from argparse import Namespace

from cargar_extracciones import load


def handler(event, context):
    event = event or {}
    args = Namespace(
        bucket=event.get("bucket") or os.environ["BUCKET_DATOS"],
        cluster_arn=event.get("cluster_arn") or os.environ["AURORA_CLUSTER_ARN"],
        secret_arn=event.get("secret_arn") or os.environ["AURORA_SECRET_ARN"],
        database=event.get("database", os.environ.get("AURORA_DATABASE", "fondos")),
        region=event.get("region", os.environ.get("AWS_REGION", "eu-west-3")),
    )
    return load(args, keys=event.get("claves"))
