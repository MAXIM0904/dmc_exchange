import uuid

from pydantic import BaseModel, Field


class FileOut(BaseModel):
    id: uuid.UUID = Field(description="Идентификатор файла")
    folder_id: int | None = Field(description="Папка. Пусто — корень")
    display_name: str = Field(description="Имя файла")
    size_bytes: int = Field(description="Размер, байты")
    mime_type: str | None = Field(description="MIME-тип")

    model_config = {"from_attributes": True}


class FilePatch(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=512, description="Новое имя файла")
    folder_id: int | None = Field(
        default=None,
        description="Новая папка. Поле null переносит файл в корень. Без поля папка не меняется",
    )
