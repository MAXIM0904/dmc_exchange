from fastapi import APIRouter

from api.v1 import activity, auth, files, folders, news, users

router_v1 = APIRouter()

router_v1.include_router(auth.router, prefix="/auth", tags=["Авторизация"])
router_v1.include_router(folders.router, prefix="/folders", tags=["Папки"])
router_v1.include_router(files.router, prefix="/files", tags=["Файлы"])
router_v1.include_router(news.router, prefix="/news", tags=["Новости"])
router_v1.include_router(users.router, prefix="/users", tags=["Пользователи"])
router_v1.include_router(activity.router, prefix="/activity", tags=["Журнал"])
