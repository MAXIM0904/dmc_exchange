import uuid

from fastapi import Depends, Request, UploadFile
from sqlalchemy import select

from db.db import Db, get_db
from db.db_models import User
from db.db_models import File as FileModel
from services.activity_log import write_activity
from services.file_storage import delete_object, save_upload, storage_path
from services.folder_tree import require_folder


async def list_files(db: Db, folder_id: int | None) -> list[FileModel]:
    query = select(FileModel).where(FileModel.folder_id == folder_id).order_by(FileModel.display_name)
    return await db.scalars(query)


async def get_file(db: Db, file_id: uuid.UUID) -> FileModel | None:
    return await db.get(FileModel, file_id)


async def record_download(db: Db, row: FileModel, user: User, request: Request) -> None:
    await write_activity(
        db,
        user=user,
        action="file.download",
        request=request,
        object_type="file",
        object_id=str(row.id),
        object_name=row.display_name,
        details={"folder_id": row.folder_id, "size_bytes": row.size_bytes},
    )
    await db.commit()


async def upload_file(
    db: Db,
    *,
    user: User,
    request: Request,
    upload: UploadFile,
    display_name: str,
    folder_id: int | None,
    max_bytes: int,
) -> FileModel:
    if folder_id is not None:
        await require_folder(db, folder_id)
    file_id = uuid.uuid4()
    storage_key, sha256, size = await save_upload(upload, file_id, max_bytes)
    row = FileModel(
        id=file_id,
        folder_id=folder_id,
        display_name=display_name,
        storage_key=storage_key,
        size_bytes=size,
        mime_type=upload.content_type,
        sha256=sha256,
        uploaded_by_id=user.id,
    )
    await db.add(row)
    try:
        await write_activity(
            db,
            user=user,
            action="file.upload",
            request=request,
            object_type="file",
            object_id=str(row.id),
            object_name=row.display_name,
            details={"folder_id": folder_id, "size_bytes": size},
        )
        await db.flush_or_duplicate()
        await db.commit()
    except Exception:
        delete_object(storage_key)
        raise
    return row


async def update_file(
    db: Db,
    *,
    user: User,
    request: Request,
    file_id: uuid.UUID,
    display_name: str | None,
    folder_id: int | None,
    folder_set: bool,
) -> FileModel | None:
    row = await get_file(db, file_id)
    if row is None:
        return None
    old_name = row.display_name
    if display_name is not None:
        row.display_name = display_name
    if folder_set:
        if folder_id is not None:
            await require_folder(db, folder_id)
        row.folder_id = folder_id
    await write_activity(
        db,
        user=user,
        action="file.update",
        request=request,
        object_type="file",
        object_id=str(row.id),
        object_name=row.display_name,
        details={"old_name": old_name, "new_name": row.display_name, "folder_id": row.folder_id},
    )
    await db.flush_or_duplicate()
    await db.commit()
    return row


async def download(db: Db, file_id: uuid.UUID, user: User, request: Request):
    row = await get_file(db, file_id)
    if row is None:
        return None
    path = storage_path(row.storage_key)
    if not path.is_file():
        return None
    await record_download(db, row, user, request)
    return row, path


async def delete_file(db: Db, *, user: User, request: Request, file_id: uuid.UUID) -> bool:
    row = await get_file(db, file_id)
    if row is None:
        return False
    key = row.storage_key
    await write_activity(
        db,
        user=user,
        action="file.delete",
        request=request,
        object_type="file",
        object_id=str(row.id),
        object_name=row.display_name,
    )
    await db.delete(row)
    await db.commit()
    delete_object(key)
    return True


class Files:
    def __init__(self, db: Db = Depends(get_db)):
        self.db = db

    async def list_in(self, folder_id: int | None) -> list[FileModel]:
        return await list_files(self.db, folder_id)

    async def download(self, file_id: uuid.UUID, user: User, request: Request):
        return await download(self.db, file_id, user, request)

    async def upload(self, **kwargs) -> FileModel:
        return await upload_file(self.db, **kwargs)

    async def update(self, **kwargs) -> FileModel | None:
        return await update_file(self.db, **kwargs)

    async def delete(self, **kwargs) -> bool:
        return await delete_file(self.db, **kwargs)
