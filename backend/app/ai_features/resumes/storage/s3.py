from __future__ import annotations

import inspect

from ..config import ResumeSettings
from ..errors import StorageError, StorageObjectMissing
from .base import ObjectStorage


_TIGRIS_ENDPOINT_MARKERS = ("tigris.dev", "storage.dev")


def _resolve_addressing_style(cfg: ResumeSettings) -> str:
    if cfg.s3_force_path_style is True:
        return "path"
    if cfg.s3_force_path_style is False:
        return "virtual"
    endpoint = (cfg.s3_endpoint_url or "").casefold()
    if any(marker in endpoint for marker in _TIGRIS_ENDPOINT_MARKERS):
        return "virtual"
    return "path"


def _build_s3_botocore_config(cfg: ResumeSettings):
    """Build botocore Config compatible with GCS HMAC, Fly.io Tigris, Blomp S3, Supabase S3, R2, MinIO, and AWS S3."""
    from botocore.config import Config

    kwargs: dict = {
        "signature_version": "s3v4",
        "s3": {"addressing_style": _resolve_addressing_style(cfg)},
        "retries": {"max_attempts": 3, "mode": "standard"},
        "connect_timeout": 5,
        "read_timeout": 30,
    }
    # botocore >= 1.36 sends AWS flexible checksum headers by default, which break third-party
    # S3 gateways (GCS HMAC, Tigris, Blomp, R2, MinIO) unless restricted to when_required.
    option_defaults = getattr(Config, "OPTION_DEFAULTS", {})
    if "request_checksum_calculation" in option_defaults:
        kwargs["request_checksum_calculation"] = "when_required"
    if "response_checksum_validation" in option_defaults:
        kwargs["response_checksum_validation"] = "when_required"
    return Config(**kwargs)


class S3Storage(ObjectStorage):
    """Works with Blomp S3, Supabase Storage S3, Cloudflare R2, MinIO, and AWS S3."""

    backend_name = "s3"

    def __init__(self, cfg: ResumeSettings) -> None:
        import boto3

        if not cfg.s3_bucket:
            raise StorageError("RESUMES_S3_BUCKET is required for the s3 backend")
        self._bucket = cfg.s3_bucket
        self._prefix = (cfg.s3_key_prefix or "").strip().strip("/")
        self._sse = cfg.s3_server_side_encryption
        self._client = boto3.client(
            "s3",
            endpoint_url=cfg.s3_endpoint_url,
            region_name=cfg.s3_region,
            aws_access_key_id=cfg.s3_access_key_id.get_secret_value()
            if cfg.s3_access_key_id
            else None,
            aws_secret_access_key=cfg.s3_secret_access_key.get_secret_value()
            if cfg.s3_secret_access_key
            else None,
            config=_build_s3_botocore_config(cfg),
        )

    def _full_key(self, key: str) -> str:
        clean = key.lstrip("/")
        return f"{self._prefix}/{clean}" if self._prefix else clean

    def put(self, key: str, data: bytes, *, content_type: str) -> None:
        extra = {"ServerSideEncryption": self._sse} if self._sse else {}
        try:
            self._client.put_object(
                Bucket=self._bucket,
                Key=self._full_key(key),
                Body=data,
                ContentType=content_type,
                **extra,
            )
        except Exception as exc:
            raise StorageError("put failed") from exc

    def get(self, key: str) -> bytes:
        from botocore.exceptions import ClientError

        try:
            return self._client.get_object(Bucket=self._bucket, Key=self._full_key(key))["Body"].read()
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"NoSuchKey", "404"}:
                raise StorageObjectMissing("missing") from exc
            raise StorageError("get failed") from exc
        except Exception as exc:
            raise StorageError("get failed") from exc

    def delete(self, key: str) -> None:
        try:
            self._client.delete_object(Bucket=self._bucket, Key=self._full_key(key))
        except Exception as exc:
            raise StorageError("delete failed") from exc

    def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            self._client.head_object(Bucket=self._bucket, Key=self._full_key(key))
            return True
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {
                "404",
                "NoSuchKey",
                "NotFound",
            }:
                return False
            raise StorageError("head failed") from exc

    def check_health(self) -> None:
        """Verify bucket reachability and credentials for /ready probes.

        Tries `head_bucket` first and falls back to `list_objects_v2(MaxKeys=1)` for
        third-party S3 gateways (e.g., Blomp / OpenStack Swift S3) where HEAD on root
        containers can return 403/405 even when object operations are permitted.
        """
        try:
            self._client.head_bucket(Bucket=self._bucket)
            return
        except Exception:
            pass
        try:
            kwargs: dict = {"Bucket": self._bucket, "MaxKeys": 1}
            if self._prefix:
                kwargs["Prefix"] = f"{self._prefix}/"
            self._client.list_objects_v2(**kwargs)
        except Exception as exc:
            raise StorageError("s3 bucket health check failed") from exc
