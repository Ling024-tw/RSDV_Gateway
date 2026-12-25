"""Ubuntu Web API 中轉端的程式入口。"""

import sys
from pathlib import Path

import uvicorn

from gateway.app import create_app
from gateway.cli import choose_listen_port, prepare_device_settings
from gateway.device_registry import DeviceRegistry
from transport_mode import choose_mode_at_startup
from key_setup import setup_gateway_key


# 原始碼執行時放在 main.py 旁邊；PyInstaller 打包後放在執行檔旁邊。
if getattr(sys, "frozen", False):
    APP_DIRECTORY = Path(sys.executable).resolve().parent
else:
    APP_DIRECTORY = Path(__file__).resolve().parent


def main() -> None:
    """準備設備設定、建立 FastAPI 並啟動 Uvicorn。"""
    choose_mode_at_startup()
    setup_gateway_key()
    registry = DeviceRegistry(APP_DIRECTORY / "devices.json")
    prepare_device_settings(registry)

    gateway_port = choose_listen_port(
        service_name="Ubuntu中轉端",
        environment_name="GATEWAY_PORT",
        default=8000,
    )
    app = create_app(registry)

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=gateway_port,
    )


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, KeyboardInterrupt) as error:
        print(f"\n程式未啟動：{error}")
        raise SystemExit(1) from error

