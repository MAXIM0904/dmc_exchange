from fastapi import HTTPException, status
from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.db import flush_or_duplicate
from db.db_models import File, Folder


async def get_folder(db: AsyncSession, folder_id: int) -> Folder | None:
    return await db.get(Folder, folder_id)


async def list_folders(db: AsyncSession, parent_id: int | None) -> list[Folder]:
    q = select(Folder).where(Folder.parent_id == parent_id).order_by(Folder.name)
    return list((await db.execute(q)).scalars().all())


async def create_folder(db: AsyncSession, *, name: str, parent_id: int | None) -> Folder:
    folder = Folder(parent_id=parent_id, name=name)
    db.add(folder)
    await flush_or_duplicate(db)
    return folder


async def folder_is_nonempty(db: AsyncSession, folder_id: int) -> bool:
    has_children = or_(
        exists().where(Folder.parent_id == folder_id),
        exists().where(File.folder_id == folder_id),
    )
    return bool((await db.execute(select(has_children))).scalar())


async def require_folder(
    db: AsyncSession,
    folder_id: int,
    *,
    not_found_status: int = status.HTTP_404_NOT_FOUND,
) -> Folder:
    row = await get_folder(db, folder_id)
    if row is None:
        raise HTTPException(status_code=not_found_status, detail="Folder not found")
    return row


async def validate_folder_parent_change(
    db: AsyncSession,
    folder_id: int,
    new_parent_id: int | None,
) -> None:
    if new_parent_id is None:
        return
    if new_parent_id == folder_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Folder cycle")
    rows = (await db.execute(select(Folder.id, Folder.parent_id))).all()
    parents = {row.id: row.parent_id for row in rows}
    if new_parent_id not in parents:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Folder not found")
    current: int | None = new_parent_id
    seen: set[int] = set()
    while current is not None:
        if current == folder_id or current in seen:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Folder cycle")
        seen.add(current)
        current = parents.get(current)
