from fastapi import HTTPException, status
from sqlalchemy import exists, or_, select
from db.db import Db
from db.db_models import File, Folder


async def get_folder(db: Db, folder_id: int) -> Folder | None:
    return await db.get(Folder, folder_id)


async def list_folders(db: Db, parent_id: int | None) -> list[Folder]:
    q = select(Folder).where(Folder.parent_id == parent_id).order_by(Folder.name)
    return await db.scalars(q)


async def create_folder(db: Db, *, name: str, parent_id: int | None) -> Folder:
    folder = Folder(parent_id=parent_id, name=name)
    await db.add(folder)
    await db.flush_or_duplicate()
    return folder


async def folder_is_nonempty(db: Db, folder_id: int) -> bool:
    has_children = or_(
        exists().where(Folder.parent_id == folder_id),
        exists().where(File.folder_id == folder_id),
    )
    return bool((await db.execute(select(has_children))).scalar())


async def require_folder(db: Db, folder_id: int) -> Folder:
    row = await get_folder(db, folder_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Folder not found")
    return row


async def validate_folder_parent_change(
    db: Db,
    folder_id: int,
    new_parent_id: int | None,
) -> None:
    if new_parent_id is None:
        return
    if new_parent_id == folder_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Folder cycle")
    ancestors = select(Folder.id, Folder.parent_id).where(Folder.id == new_parent_id).cte(recursive=True)
    ancestors = ancestors.union(
        select(Folder.id, Folder.parent_id).where(Folder.id == ancestors.c.parent_id)
    )
    ids = await db.scalars(select(ancestors.c.id))
    if not ids:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Folder not found")
    if folder_id in ids:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Folder cycle")
