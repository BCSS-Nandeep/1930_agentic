"""Local filesystem object store. S3/MinIO can be added later without changing callers."""

from __future__ import annotations

import hashlib
from pathlib import Path

from app.config import get_settings


class ObjectStore:
    def put(self, key: str, data: bytes, mime: str) -> dict:
        root = get_settings().resolved_storage_dir
        path = root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        return {
            "storage_reference": str(path),
            "file_hash": digest,
            "file_size": len(data),
            "mime_type": mime,
        }
