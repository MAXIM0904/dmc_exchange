from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from core.deps import get_current_user, require_perm
from db import DuplicateRecordError
from db.db_models import User
from services.folders import Folders

router = APIRouter()


class FolderOut(BaseModel):
    id: int = Field(description="Идентификатор папки")
    parent_id: int | None = Field(description="Родительская папка. Пусто — корень")
    name: str = Field(description="Имя папки")

    model_config = {"from_attributes": True}


class FolderPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255, description="Новое имя")
    parent_id: int | None = Field(
        default=None,
        description="Новый родитель. Поле null переносит папку в корень. Без поля родитель не меняется",
    )


@router.get("", response_model=list[FolderOut], summary="Список папок")
async def list_folder_rows(
    parent_id: int | None = Query(default=None, description="Родительская папка. Без параметра — корень"),
    user: User = Depends(get_current_user),
    folders: Folders = Depends(),
):
    return await folders.list_in(parent_id)


@router.post("", response_model=FolderOut, status_code=201, summary="Создать папку")
async def create_folder_row(
    request: Request,
    name: Annotated[str, Body(min_length=1, max_length=255, description="Имя папки")],
    parent_id: Annotated[int | None, Body(description="Родительская папка. Без поля — корень")] = None,
    user: User = Depends(require_perm("perm_files_upload")),
    folders: Folders = Depends(),
):
    try:
        return await folders.create(user=user, request=request, name=name, parent_id=parent_id)
    except DuplicateRecordError:
        raise HTTPException(status_code=409, detail="Folder exists")


@router.patch("/{folder_id}", response_model=FolderOut, summary="Переименовать или перенести папку")
async def patch_folder(
    folder_id: int,
    body: FolderPatch,
    request: Request,
    user: User = Depends(require_perm("perm_files_upload")),
    folders: Folders = Depends(),
):
    try:
        folder = await folders.update(
            user=user,
            request=request,
            folder_id=folder_id,
            changes=body.model_dump(exclude_unset=True),
        )
    except DuplicateRecordError:
        raise HTTPException(status_code=409, detail="Folder exists")
    if folder is None:
        raise HTTPException(status_code=404, detail="Not found")
    return folder


@router.delete("/{folder_id}", status_code=204, summary="Удалить пустую папку")
async def delete_folder(
    folder_id: int,
    request: Request,
    user: User = Depends(require_perm("perm_files_upload")),
    folders: Folders = Depends(),
):
    result = await folders.delete(user=user, request=request, folder_id=folder_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Not found")
    if result == "not_empty":
        raise HTTPException(status_code=409, detail="Folder not empty")
