import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse

from api.v1.schema.schema_files import FileOut, FilePatch
from core.config import settings
from core.deps import get_current_user, require_perm
from db import DuplicateRecordError
from db.db_models import User
from services.file_storage import FileTooLarge, basename_only, delete_object, storage_path
from services.files import Files

router = APIRouter()


@router.get("", response_model=list[FileOut], summary="Список файлов")
async def list_files(
    folder_id: int | None = Query(default=None, description="Папка. Без параметра — корень"),
    user: User = Depends(get_current_user),
    files: Files = Depends(),
):
    return await files.list_in(folder_id)


@router.get("/{file_id}/content", summary="Скачать файл")
async def download_file(
    file_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    files: Files = Depends(),
):
    row = await files.get(file_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    path = storage_path(row.storage_key)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    await files.record_download(row, user, request)
    return FileResponse(path, filename=row.display_name, media_type=row.mime_type or "application/octet-stream")


@router.post("", response_model=FileOut, status_code=201, summary="Загрузить файл")
async def upload_file(
    request: Request,
    upload: UploadFile = File(...),
    folder_id: int | None = Form(default=None, description="Папка. Без параметра — корень"),
    user: User = Depends(require_perm("perm_files_upload")),
    files: Files = Depends(),
):
    display_name = basename_only(upload.filename or "file")
    if not display_name or len(display_name) > 512:
        raise HTTPException(status_code=422, detail="Invalid file name")
    try:
        return await files.upload(
            user=user,
            request=request,
            upload=upload,
            display_name=display_name,
            folder_id=folder_id,
            max_bytes=settings.max_file_size_bytes,
        )
    except FileTooLarge:
        raise HTTPException(status_code=413, detail="File too large")
    except DuplicateRecordError:
        raise HTTPException(status_code=409, detail="File exists")


@router.patch("/{file_id}", response_model=FileOut, summary="Переименовать или перенести файл")
async def patch_file(
    file_id: uuid.UUID,
    body: FilePatch,
    request: Request,
    user: User = Depends(require_perm("perm_files_upload")),
    files: Files = Depends(),
):
    display_name = None
    if body.display_name is not None:
        display_name = basename_only(body.display_name)
        if not display_name or len(display_name) > 512:
            raise HTTPException(status_code=422, detail="Invalid file name")
    try:
        row = await files.update(
            user=user,
            request=request,
            file_id=file_id,
            display_name=display_name,
            folder_id=body.folder_id,
            folder_set="folder_id" in body.model_fields_set,
        )
    except DuplicateRecordError:
        raise HTTPException(status_code=409, detail="File exists")
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    return row


@router.delete("/{file_id}", status_code=204, summary="Удалить файл")
async def delete_file(
    file_id: uuid.UUID,
    request: Request,
    user: User = Depends(require_perm("perm_files_upload")),
    files: Files = Depends(),
):
    key = await files.delete(user=user, request=request, file_id=file_id)
    if key is None:
        raise HTTPException(status_code=404, detail="Not found")
    delete_object(key)
