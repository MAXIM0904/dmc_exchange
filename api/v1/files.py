import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1.schema.schema_files import FileOut, FilePatch
from core.config import settings
from core.deps import get_current_user, require_perm
from db import DuplicateRecordError, flush_or_duplicate, get_db
from db.db_models import User
from db.db_models import File as FileModel
from services.activity_log import write_activity
from services.file_storage import (
    FileTooLarge,
    basename_only,
    delete_object,
    save_upload,
    storage_path,
)
from services.folder_tree import require_folder

router = APIRouter()


@router.get("", response_model=list[FileOut], summary="Список файлов")
async def list_files(
    folder_id: int | None = Query(default=None, description="Папка. Без параметра — корень"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(FileModel).where(FileModel.folder_id == folder_id).order_by(FileModel.display_name)
    return list((await db.execute(q)).scalars().all())


@router.get("/{file_id}/content", summary="Скачать файл")
async def download_file(
    file_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(FileModel, file_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    path = storage_path(row.storage_key)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Not found")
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
    return FileResponse(path, filename=row.display_name, media_type=row.mime_type or "application/octet-stream")


@router.post("", response_model=FileOut, status_code=201, summary="Загрузить файл")
async def upload_file(
    request: Request,
    upload: UploadFile = File(...),
    folder_id: int | None = Form(default=None, description="Папка. Без параметра — корень"),
    user: User = Depends(require_perm("perm_files_upload")),
    db: AsyncSession = Depends(get_db),
):
    display_name = basename_only(upload.filename or "file")
    if not display_name or len(display_name) > 512:
        raise HTTPException(status_code=422, detail="Invalid file name")
    if folder_id is not None:
        await require_folder(db, folder_id)
    file_id = uuid.uuid4()
    try:
        storage_key, sha256, size = await save_upload(upload, file_id, settings.max_file_size_bytes)
    except FileTooLarge:
        raise HTTPException(status_code=413, detail="File too large")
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
    db.add(row)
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
        await flush_or_duplicate(db)
        await db.commit()
    except DuplicateRecordError:
        delete_object(storage_key)
        raise HTTPException(status_code=409, detail="File exists")
    except Exception:
        delete_object(storage_key)
        raise
    return row


@router.patch("/{file_id}", response_model=FileOut, summary="Переименовать или перенести файл")
async def patch_file(
    file_id: uuid.UUID,
    body: FilePatch,
    request: Request,
    user: User = Depends(require_perm("perm_files_upload")),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(FileModel, file_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    old_name = row.display_name
    if body.display_name is not None:
        display_name = basename_only(body.display_name)
        if not display_name or len(display_name) > 512:
            raise HTTPException(status_code=422, detail="Invalid file name")
        row.display_name = display_name
    if "folder_id" in body.model_fields_set:
        if body.folder_id is not None:
            await require_folder(db, body.folder_id)
        row.folder_id = body.folder_id
    try:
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
        await flush_or_duplicate(db)
        await db.commit()
    except DuplicateRecordError:
        raise HTTPException(status_code=409, detail="File exists")
    return row


@router.delete("/{file_id}", status_code=204, summary="Удалить файл")
async def delete_file(
    file_id: uuid.UUID,
    request: Request,
    user: User = Depends(require_perm("perm_files_upload")),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(FileModel, file_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    key = row.storage_key
    name = row.display_name
    await write_activity(
        db,
        user=user,
        action="file.delete",
        request=request,
        object_type="file",
        object_id=str(row.id),
        object_name=name,
    )
    await db.delete(row)
    await db.commit()
    delete_object(key)
