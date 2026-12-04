import hashlib
import os
import uuid
from pathlib import Path
from typing import Protocol

from core.config import settings


class AsyncChunkReader(Protocol):
    async def read(self, size: int = -1) -> bytes: ...


class FileTooLarge(Exception):
    pass


def storage_path(storage_key: str) -> Path:
    return Path(settings.files_dir) / storage_key


def make_storage_key(file_id: uuid.UUID) -> str:
    s = str(file_id)
    return f"{s[:2]}/{s}"


async def save_upload(upload: AsyncChunkReader, file_id: uuid.UUID, max_bytes: int) -> tuple[str, str, int]:
    key = make_storage_key(file_id)
    path = storage_path(key)
    part = path.with_name(path.name + ".part")
    path.parent.mkdir(parents=True, exist_ok=True)
    hasher = hashlib.sha256()
    size = 0
    try:
        with part.open("wb") as out:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise FileTooLarge
                hasher.update(chunk)
                out.write(chunk)
        os.replace(part, path)
    except Exception:
        part.unlink(missing_ok=True)
        raise
    return key, hasher.hexdigest(), size


def delete_object(storage_key: str) -> None:
    path = storage_path(storage_key)
    if path.is_file():
        path.unlink()


def basename_only(name: str) -> str:
    return os.path.basename(name.replace("\\", "/"))
