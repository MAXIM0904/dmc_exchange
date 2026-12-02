from fastapi import Depends, Request

from db.db import Db, get_db
from db.db_models import Folder, User
from services.activity_log import write_activity
from services.folder_tree import (
    create_folder,
    folder_is_nonempty,
    get_folder,
    list_folders,
    require_folder,
    validate_folder_parent_change,
)


class Folders:
    def __init__(self, db: Db = Depends(get_db)):
        self.db = db

    async def list_in(self, parent_id: int | None) -> list[Folder]:
        return await list_folders(self.db, parent_id)

    async def create(self, *, user: User, request: Request, name: str, parent_id: int | None) -> Folder:
        if parent_id is not None:
            await require_folder(self.db, parent_id)
        folder = await create_folder(self.db, name=name, parent_id=parent_id)
        await write_activity(
            self.db,
            user=user,
            action="folder.create",
            request=request,
            object_type="folder",
            object_id=str(folder.id),
            object_name=folder.name,
        )
        await self.db.commit()
        return folder

    async def update(
        self,
        *,
        user: User,
        request: Request,
        folder_id: int,
        changes: dict,
    ) -> Folder | None:
        folder = await get_folder(self.db, folder_id)
        if folder is None:
            return None
        old_name = folder.name
        if changes.get("name") is not None:
            folder.name = changes["name"]
        if "parent_id" in changes:
            await validate_folder_parent_change(self.db, folder_id, changes["parent_id"])
            folder.parent_id = changes["parent_id"]
        await write_activity(
            self.db,
            user=user,
            action="folder.update",
            request=request,
            object_type="folder",
            object_id=str(folder.id),
            object_name=folder.name,
            details={"old_name": old_name, "new_name": folder.name},
        )
        await self.db.flush_or_duplicate()
        await self.db.commit()
        return folder

    async def delete(self, *, user: User, request: Request, folder_id: int) -> str | None:
        folder = await get_folder(self.db, folder_id)
        if folder is None:
            return None
        if await folder_is_nonempty(self.db, folder_id):
            return "not_empty"
        await write_activity(
            self.db,
            user=user,
            action="folder.delete",
            request=request,
            object_type="folder",
            object_id=str(folder.id),
            object_name=folder.name,
        )
        await self.db.delete(folder)
        await self.db.commit()
        return "deleted"
