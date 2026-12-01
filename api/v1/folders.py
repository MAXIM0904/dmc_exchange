from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1.schema.schema_folders import FolderCreate, FolderOut, FolderPatch
from core.deps import get_current_user, require_perm
from db import DuplicateRecordError, flush_or_duplicate, get_db
from db.db_models import User
from services.activity_log import write_activity
from services.folder_tree import (
    create_folder,
    folder_is_nonempty,
    get_folder,
    list_folders,
    require_folder,
    validate_folder_parent_change,
)

router = APIRouter()


@router.get("", response_model=list[FolderOut], summary="Список папок")
async def list_folder_rows(
    parent_id: int | None = Query(default=None, description="Родительская папка. Без параметра — корень"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await list_folders(db, parent_id)


@router.post("", response_model=FolderOut, status_code=201, summary="Создать папку")
async def create_folder_row(
    body: FolderCreate,
    request: Request,
    user: User = Depends(require_perm("perm_files_upload")),
    db: AsyncSession = Depends(get_db),
):
    if body.parent_id is not None:
        await require_folder(db, body.parent_id)
    try:
        folder = await create_folder(db, name=body.name, parent_id=body.parent_id)
        await write_activity(
            db,
            user=user,
            action="folder.create",
            request=request,
            object_type="folder",
            object_id=str(folder.id),
            object_name=folder.name,
        )
        await db.commit()
    except DuplicateRecordError:
        raise HTTPException(status_code=409, detail="Folder exists")
    return folder


@router.patch("/{folder_id}", response_model=FolderOut, summary="Переименовать или перенести папку")
async def patch_folder(
    folder_id: int,
    body: FolderPatch,
    request: Request,
    user: User = Depends(require_perm("perm_files_upload")),
    db: AsyncSession = Depends(get_db),
):
    folder = await get_folder(db, folder_id)
    if folder is None:
        raise HTTPException(status_code=404, detail="Not found")
    old_name = folder.name
    if body.name is not None:
        folder.name = body.name
    if "parent_id" in body.model_fields_set:
        await validate_folder_parent_change(db, folder_id, body.parent_id)
        folder.parent_id = body.parent_id
    try:
        await write_activity(
            db,
            user=user,
            action="folder.update",
            request=request,
            object_type="folder",
            object_id=str(folder.id),
            object_name=folder.name,
            details={"old_name": old_name, "new_name": folder.name},
        )
        await flush_or_duplicate(db)
        await db.commit()
    except DuplicateRecordError:
        raise HTTPException(status_code=409, detail="Folder exists")
    return folder


@router.delete("/{folder_id}", status_code=204, summary="Удалить пустую папку")
async def delete_folder(
    folder_id: int,
    request: Request,
    user: User = Depends(require_perm("perm_files_upload")),
    db: AsyncSession = Depends(get_db),
):
    folder = await get_folder(db, folder_id)
    if folder is None:
        raise HTTPException(status_code=404, detail="Not found")
    if await folder_is_nonempty(db, folder_id):
        raise HTTPException(status_code=409, detail="Folder not empty")
    await write_activity(
        db,
        user=user,
        action="folder.delete",
        request=request,
        object_type="folder",
        object_id=str(folder.id),
        object_name=folder.name,
    )
    await db.delete(folder)
    await db.commit()
