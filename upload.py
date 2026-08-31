"""Sube los CSV de data/fincaraiz/ a S3, manteniendo el particionado por fecha.

Local:  data/fincaraiz/fecha=2026-08-31/anuncios.csv
S3:     s3://<RAW_BUCKET>/raw/fincaraiz/fecha=2026-08-31/anuncios.csv
"""

from __future__ import annotations

import os
from pathlib import Path

import boto3
from botocore.exceptions import ClientError
from dotenv import load_dotenv

LOCAL = Path("data/fincaraiz")
PREFIJO = "raw/fincaraiz"


def _bucket_env() -> str:
    load_dotenv()
    bucket = os.environ.get("RAW_BUCKET")
    if not bucket:
        raise SystemExit("Falta RAW_BUCKET en el .env (y las credenciales de AWS Academy).")
    return bucket


def crear_bucket_si_no_existe() -> str:
    """Crea el bucket privado si no existe. Idempotente. Devuelve su nombre."""
    bucket = _bucket_env()
    region = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
    s3 = boto3.client("s3")

    try:
        s3.head_bucket(Bucket=bucket)
        print(f"Bucket {bucket} ya existe.")
        return bucket
    except ClientError:
        pass  # no existe (o no es nuestro): intentamos crearlo

    # us-east-1 es la excepción: NO se le pasa LocationConstraint.
    kw = {} if region == "us-east-1" else {
        "CreateBucketConfiguration": {"LocationConstraint": region}
    }
    s3.create_bucket(Bucket=bucket, **kw)
    s3.put_public_access_block(
        Bucket=bucket,
        PublicAccessBlockConfiguration={
            "BlockPublicAcls": True, "IgnorePublicAcls": True,
            "BlockPublicPolicy": True, "RestrictPublicBuckets": True,
        },
    )
    print(f"Bucket {bucket} creado.")
    return bucket


def subir(local: Path = LOCAL, prefijo: str = PREFIJO) -> int:
    """Sube todos los .csv bajo `local` a S3. Devuelve cuántos subió."""
    bucket = crear_bucket_si_no_existe()
    s3 = boto3.client("s3")

    n = 0
    for archivo in sorted(local.rglob("*.csv")):
        key = f"{prefijo}/{archivo.relative_to(local).as_posix()}"
        s3.upload_file(str(archivo), bucket, key, ExtraArgs={"ContentType": "text/csv"})
        print(f"  s3://{bucket}/{key}")
        n += 1
    return n


if __name__ == "__main__":
    total = subir()
    print(f"\n{total} archivos subidos.")
