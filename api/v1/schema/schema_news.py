from pydantic import BaseModel, Field


class NewsOut(BaseModel):
    id: int = Field(description="Идентификатор новости")
    title: str = Field(description="Заголовок")
    body: str = Field(description="Текст")
    author_id: int = Field(description="Автор")
    is_published: bool = Field(description="Опубликована")

    model_config = {"from_attributes": True}


class NewsCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=512, description="Заголовок")
    body: str = Field(..., min_length=1, description="Текст")
    is_published: bool = Field(default=True, description="Сразу опубликовать")


class NewsPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=512, description="Новый заголовок")
    body: str | None = Field(default=None, description="Новый текст")
    is_published: bool | None = Field(default=None, description="Признак публикации")
