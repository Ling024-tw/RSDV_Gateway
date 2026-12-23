"""設備設定的驗證、保存、載入與 URL 建立功能。"""

import json
from ipaddress import AddressValueError, IPv4Address
from pathlib import Path
from typing import Any


class DeviceRegistry:
    """管理中轉端目前已登記的所有目標設備。"""

    def __init__(self, config_file: Path):
        self.config_file = config_file
        self.devices: dict[str, dict[str, Any]] = {}

    def get(self, name: str) -> dict[str, Any] | None:
        """取得指定設備設定；不存在時回傳 None。"""
        return self.devices.get(name)

    def get_all(self) -> dict[str, dict[str, Any]]:
        """取得目前設備設定。"""
        return self.devices

    def names(self) -> list[str]:
        """取得所有設備名稱。"""
        return list(self.devices.keys())

    def set_device(
        self,
        name: str,
        config: dict[str, Any],
    ) -> None:
        """新增或更新一台設備。"""
        self.devices[name] = config

    def remove_device(self, name: str) -> None:
        """移除指定設備。"""
        del self.devices[name]

    def clear(self) -> None:
        """清除目前所有設備。"""
        self.devices.clear()

    def snapshot(self) -> dict[str, dict[str, Any]]:
        """建立可供取消修改時還原的設備設定副本。"""
        return {
            name: config.copy()
            for name, config in self.devices.items()
        }

    def restore(self, devices: dict[str, dict[str, Any]]) -> None:
        """以指定內容取代目前設備設定。"""
        self.devices.clear()
        self.devices.update(
            {
                name: config.copy()
                for name, config in devices.items()
            }
        )

    @staticmethod
    def build_receive_url_from_config(
        config: dict[str, Any],
    ) -> str:
        """依設備設定建立資料接收 URL。"""
        return (
            f"http://{config['ip']}:{config['port']}"
            f"{config['api_path']}"
        )

    @staticmethod
    def build_capabilities_url_from_config(
        config: dict[str, Any],
    ) -> str:
        """依設備設定建立服務查詢 URL。"""
        return (
            f"http://{config['ip']}:{config['port']}"
            "/api/capabilities"
        )

    def build_receive_url(self, name: str) -> str | None:
        """建立指定設備的資料接收 URL。"""
        config = self.get(name)

        if config is None:
            return None

        return self.build_receive_url_from_config(config)

    def build_capabilities_url(self, name: str) -> str | None:
        """建立指定設備的服務查詢 URL。"""
        config = self.get(name)

        if config is None:
            return None

        return self.build_capabilities_url_from_config(config)

    @staticmethod
    def validate_saved_devices(
        data: Any,
    ) -> dict[str, dict[str, Any]]:
        """驗證 devices.json 的格式與內容。"""
        if not isinstance(data, dict):
            raise ValueError("設定檔最外層必須是 JSON object")

        devices = data.get("devices")

        if not isinstance(devices, dict) or not devices:
            raise ValueError("設定檔沒有任何目標設備")

        validated: dict[str, dict[str, Any]] = {}

        for name, config in devices.items():
            if not isinstance(name, str) or not name.strip():
                raise ValueError("設備名稱格式錯誤")

            if not isinstance(config, dict):
                raise ValueError(f"{name} 的設備設定格式錯誤")

            ip_address = config.get("ip")
            port = config.get("port")
            api_path = config.get("api_path")

            if not isinstance(ip_address, str):
                raise ValueError(f"{name} 的 IP 格式錯誤")

            try:
                IPv4Address(ip_address)
            except AddressValueError as error:
                raise ValueError(
                    f"{name} 的 IP 格式錯誤"
                ) from error

            if isinstance(port, bool) or not isinstance(port, int):
                raise ValueError(f"{name} 的 port 格式錯誤")

            if not 1 <= port <= 65535:
                raise ValueError(f"{name} 的 port 超出範圍")

            if (
                not isinstance(api_path, str)
                or not api_path.startswith("/")
            ):
                raise ValueError(f"{name} 的 API 路徑格式錯誤")

            validated[name] = {
                "ip": ip_address,
                "port": port,
                "api_path": api_path,
            }

        return validated

    def load(self) -> None:
        """從 devices.json 載入並驗證設備設定。"""
        try:
            raw_data = json.loads(
                self.config_file.read_text(encoding="utf-8")
            )
            saved_devices = self.validate_saved_devices(raw_data)

        except (OSError, json.JSONDecodeError, ValueError) as error:
            raise RuntimeError(
                f"無法讀取設備設定：{error}"
            ) from error

        self.restore(saved_devices)

    def save(self) -> None:
        """使用暫存檔安全地寫入 devices.json。"""
        payload = {
            "version": 1,
            "devices": self.devices,
        }
        temporary_file = self.config_file.with_suffix(".json.tmp")

        try:
            temporary_file.write_text(
                json.dumps(
                    payload,
                    ensure_ascii=False,
                    indent=2,
                ) + "\n",
                encoding="utf-8",
            )
            temporary_file.replace(self.config_file)

        except OSError as error:
            raise RuntimeError(
                f"無法儲存設備設定：{error}"
            ) from error

        print(f"設備設定已儲存至：{self.config_file}")

