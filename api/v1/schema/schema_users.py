from pydantic import BaseModel, Field


class PermissionsBody(BaseModel):
    perm_files_upload: bool | None = Field(default=None, description="Загрузка файлов и правка папок")
    perm_news_publish: bool | None = Field(default=None, description="Публикация новостей")
    perm_users_manage: bool | None = Field(default=None, description="Управление правами и журнал")


class UserPermsOut(BaseModel):
    id: int = Field(description="Идентификатор пользователя")
    login: str = Field(description="Логин")
    perm_files_upload: bool = Field(description="Загрузка файлов и правка папок")
    perm_news_publish: bool = Field(description="Публикация новостей")
    perm_users_manage: bool = Field(description="Управление правами и журнал")

    model_config = {"from_attributes": True}
