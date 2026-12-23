"""FastAPI application 建立功能。"""

from fastapi import FastAPI

from gateway.device_registry import DeviceRegistry
from gateway.routes import router


def create_app(device_registry: DeviceRegistry) -> FastAPI:
    """建立中轉端 FastAPI application 並掛載共用設備設定。"""
    app = FastAPI(
        title="Web API Gateway",
        description="設備資料查詢及轉送服務",
    )
    app.state.device_registry = device_registry
    app.include_router(router)
    return app

