import argparse
import uuid
import importlib.util
import inspect
import json
from collections import OrderedDict
from threading import Lock

from crypto_utils import CryptoError, decrypt_json, encrypt_json
from transport_mode import get_mode, choose_mode_at_startup
from key_setup import setup_device_key
import os
import sys
import threading
import time
from ipaddress import AddressValueError, IPv4Address
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field


DEFAULT_GATEWAY_IP = "192.168.1.102"
DEFAULT_GATEWAY_PORT = 8000
DEFAULT_RECEIVER_PORT = 8080
REQUEST_TIMEOUT = 10

if getattr(sys, "frozen", False):
    APP_DIRECTORY = Path(sys.executable).resolve().parent
else:
    APP_DIRECTORY = Path(__file__).resolve().parent

PLUGIN_DIRECTORY = APP_DIRECTORY / "plugins"

app = FastAPI(title="Device Node API")

# 啟動時會由使用者輸入，API endpoint會使用這些設定。
DEVICE_NAME = "device"
SERVICES: dict[str, dict[str, Any]] = {}
LOADED_PLUGINS: list[dict[str, str]] = []


class TransferMessage(BaseModel):
    """Ubuntu 中轉端傳入的固定JSON格式。"""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1)
    target: str = Field(min_length=1)
    action: str = Field(min_length=1)
    parameters: dict[str, Any]


# ==========================================================
# 外掛模組載入
# ==========================================================

def discover_plugins() -> dict[str, Path]:
    """尋找plugins資料夾內可載入的.py外掛。"""
    if not PLUGIN_DIRECTORY.is_dir():
        raise RuntimeError(
            f"找不到外掛資料夾：{PLUGIN_DIRECTORY}"
        )

    plugins: dict[str, Path] = {}

    for plugin_path in sorted(PLUGIN_DIRECTORY.glob("*.py")):
        if plugin_path.name == "__init__.py":
            continue
        if plugin_path.stem.startswith("_"):
            continue

        plugins[plugin_path.stem] = plugin_path

    return plugins


def import_plugin(plugin_name: str, plugin_path: Path) -> ModuleType:
    """只從已找到的本機plugins資料夾載入外掛。"""
    module_name = f"device_node_plugin_{plugin_name}"
    specification = importlib.util.spec_from_file_location(
        module_name,
        plugin_path,
    )

    if specification is None or specification.loader is None:
        raise RuntimeError(f"無法建立外掛載入器：{plugin_name}")

    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def validate_services(
    plugin_name: str,
    services: Any,
) -> dict[str, dict[str, Any]]:
    """檢查外掛register()回傳的服務格式。"""
    if not isinstance(services, dict) or not services:
        raise RuntimeError(
            f"外掛{plugin_name}的register()必須回傳非空白 dict"
        )

    validated: dict[str, dict[str, Any]] = {}

    for action_name, service in services.items():
        if not isinstance(action_name, str) or not action_name.strip():
            raise RuntimeError(
                f"外掛{plugin_name}包含無效的action名稱"
            )

        if not isinstance(service, dict):
            raise RuntimeError(
                f"外掛{plugin_name}的{action_name}必須是dict"
            )

        handler = service.get("handler")
        parameters = service.get("parameters", {})
        description = service.get("description", "")

        if not callable(handler):
            raise RuntimeError(
                f"外掛{plugin_name}的{action_name}缺少handler"
            )

        if not isinstance(parameters, dict):
            raise RuntimeError(
                f"外掛{plugin_name}的{action_name}.parameters格式錯誤"
            )

        if not isinstance(description, str):
            raise RuntimeError(
                f"外掛{plugin_name}的{action_name}.description格式錯誤"
            )

        validated[action_name] = {
            "description": description,
            "parameters": parameters,
            "handler": handler,
        }

    return validated


def load_plugins(plugin_names: list[str]) -> None:
    """載入一個或多個外掛，並合併所有action。"""
    available_plugins = discover_plugins()
    SERVICES.clear()
    LOADED_PLUGINS.clear()

    for plugin_name in plugin_names:
        plugin_path = available_plugins.get(plugin_name)

        if plugin_path is None:
            raise RuntimeError(
                f"找不到外掛{plugin_name}；可用外掛："
                f"{', '.join(available_plugins.keys())}"
            )

        module = import_plugin(plugin_name, plugin_path)
        register = getattr(module, "register", None)

        if not callable(register):
            raise RuntimeError(
                f"外掛{plugin_name}缺少register()"
            )

        plugin_services = validate_services(
            plugin_name,
            register(),
        )

        duplicated_actions = set(SERVICES) & set(plugin_services)

        if duplicated_actions:
            duplicated_text = ", ".join(sorted(duplicated_actions))
            raise RuntimeError(
                f"外掛{plugin_name}的action名稱重複："
                f"{duplicated_text}"
            )

        SERVICES.update(plugin_services)
        LOADED_PLUGINS.append(
            {
                "module": plugin_name,
                "name": str(
                    getattr(module, "PLUGIN_NAME", plugin_name)
                ),
                "description": str(
                    getattr(module, "PLUGIN_DESCRIPTION", "")
                ),
            }
        )


def input_plugin_names() -> list[str]:
    """顯示外掛編號，並讓使用者選擇一個或多個外掛。"""
    available_plugins = discover_plugins()

    if not available_plugins:
        raise RuntimeError("plugins 資料夾內沒有可用外掛")

    print("")
    print("========================================")
    print("可使用的外掛模組")
    print("========================================")

    plugin_names = list(available_plugins.keys())

    for index, plugin_name in enumerate(plugin_names, start=1):
        print(f"{index}. {plugin_name}")

    while True:
        answer = input(
            "請輸入要載入的外掛編號"
            "（多個編號使用逗號分隔，例如 1,2）："
        ).strip()
        number_texts = [
            number.strip()
            for number in answer.split(",")
            if number.strip()
        ]

        if not number_texts:
            print("至少要輸入一個外掛編號")
            continue

        try:
            selected_numbers = [
                int(number_text)
                for number_text in number_texts
            ]
        except ValueError:
            print("請使用數字選擇外掛，例如 1,2")
            continue

        if len(selected_numbers) != len(set(selected_numbers)):
            print("外掛編號不能重複")
            continue

        if any(
            number < 1 or number > len(plugin_names)
            for number in selected_numbers
        ):
            print("外掛編號超出範圍")
            continue

        return [
            plugin_names[number - 1]
            for number in selected_numbers
        ]


# ==========================================================
# Receiver Web API
# ==========================================================

@app.get("/health")
async def health():
    """確認整合節點的Receiver是否正在運行。"""
    return {
        "status": "healthy",
        "device": DEVICE_NAME,
        "loaded_plugins": LOADED_PLUGINS,
    }


@app.get("/api/capabilities")
async def get_capabilities():
    """列出目前外掛提供的所有服務與參數格式。"""
    return {
        "device": DEVICE_NAME,
        "loaded_plugins": LOADED_PLUGINS,
        "actions": {
            action_name: {
                "description": service["description"],
                "parameters": service["parameters"],
            }
            for action_name, service in SERVICES.items()
        },
    }


# In-memory replay check: intentionally scoped to one receiver process.
# Deploy persistent/shared replay storage if using multiple workers or across restarts.
SEEN_NONCES: OrderedDict[str, None] = OrderedDict()
SEEN_NONCES_LOCK = Lock()
REPLAY_LIMIT = 10000


@app.post("/api/receive_encrypted")
async def receive_encrypted(envelope: dict[str, Any]):
    """Verify AES-GCM before running plugins. Reject tampering and repeated nonces."""
    if get_mode() != "aesgcm":
        raise HTTPException(status_code=403, detail="Receiver 目前為明文模式")
    try:
        payload = decrypt_json(envelope, purpose="gateway-receiver-request")
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except CryptoError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    nonce = envelope["nonce"]
    with SEEN_NONCES_LOCK:
        if nonce in SEEN_NONCES:
            raise HTTPException(status_code=409, detail="重複封包：Nonce 已使用")
        SEEN_NONCES[nonce] = None
        if len(SEEN_NONCES) > REPLAY_LIMIT:
            SEEN_NONCES.popitem(last=False)

    try:
        message = TransferMessage.model_validate(payload)
    except ValueError as error:
        raise HTTPException(status_code=422, detail="解密後 JSON 格式錯誤") from error
    result = await process_message(message)
    # Every successful response is encrypted, including the result and original request metadata.
    return encrypt_json({"request_nonce": nonce, "data": result},
                        purpose="receiver-gateway-response")


@app.post("/api/receive")
async def receive_data(message: TransferMessage):
    """Legacy plaintext endpoint: disabled by default for encrypted demonstrations."""
    if get_mode() != "plaintext":
        raise HTTPException(status_code=403, detail="Receiver 目前為加密模式，請使用 /api/receive_encrypted")
    return await process_message(message)


async def process_message(message: TransferMessage):
    """Process an already verified/decrypted command."""
    if message.target != DEVICE_NAME:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "JSON的target與本機設備名稱不一致",
                "target": message.target,
                "device": DEVICE_NAME,
            },
        )

    service = SERVICES.get(message.action)

    if service is None:
        raise HTTPException(
            status_code=400,
            detail={
                "message": f"不支援的動作：{message.action}",
                "available_actions": list(SERVICES.keys()),
            },
        )

    print("", flush=True)
    print("========================================", flush=True)
    print("收到中轉端傳來的資料", flush=True)
    print("========================================", flush=True)
    print(f"來源端：{message.source}", flush=True)
    print(f"接收端：{message.target}", flush=True)
    print(f"動作：{message.action}", flush=True)
    print(f"參數：{message.parameters}", flush=True)

    handler = service["handler"]

    try:
        result = handler(message.parameters)

        if inspect.isawaitable(result):
            result = await result

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error),
        ) from error
    except HTTPException:
        raise
    except Exception as error:
        print(f"外掛執行失敗：{error}", flush=True)
        raise HTTPException(
            status_code=500,
            detail=f"外掛執行失敗：{error}",
        ) from error

    print(f"處理結果：{result}", flush=True)

    return {
        "received": True,
        "processed": True,
        "source": message.source,
        "target": message.target,
        "action": message.action,
        "result": result,
        "message": "接收端已完成資料處理",
        "received_data": jsonable_encoder(message),
    }


# ==========================================================
# Sender HTTP與互動功能
# ==========================================================

def input_ipv4(prompt: str, default: str) -> str:
    """輸入並驗證IPv4位址。"""
    while True:
        value = input(f"{prompt} [預設{default}]：").strip()
        ip_address = value or default

        try:
            IPv4Address(ip_address)
            return ip_address
        except AddressValueError:
            print("IP格式錯誤")


def input_port(prompt: str, default: int) -> int:
    """輸入並驗證port。"""
    while True:
        value = input(f"{prompt} [預設{default}]：").strip()

        if value == "":
            return default

        try:
            port = int(value)
        except ValueError:
            print("Port必須是整數")
            continue

        if 1024 <= port <= 65535:
            return port

        print("Port 必須介於1024到65535")


def input_nonempty(prompt: str, default: str | None = None) -> str:
    """輸入不可為空白的文字。"""
    while True:
        hint = f" [預設{default}]" if default else ""
        value = input(f"{prompt}{hint}：").strip()

        if value:
            return value
        if default is not None:
            return default

        print("內容不能空白")


def input_yes_no(prompt: str, default: bool = True) -> bool:
    """讀取y/n；直接按Enter時採用 default。"""
    hint = "Y/n" if default else "y/N"

    while True:
        answer = input(f"{prompt} [{hint}]：").strip().lower()

        if answer == "":
            return default
        if answer in {"y", "yes"}:
            return True
        if answer in {"n", "no"}:
            return False

        print("請輸入y或n")


def decode_json(data: bytes) -> Any:
    """將HTTP回應解碼成JSON。"""
    text = data.decode("utf-8")

    if not text:
        return {}

    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise RuntimeError(
            f"伺服器沒有回傳有效JSON：{text}"
        ) from error


def request_json(
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
) -> Any:
    """使用Python標準函式庫傳送與接收JSON。"""
    body = None
    headers = {"Accept": "application/json"}

    if payload is not None:
        body = json.dumps(
            payload,
            ensure_ascii=False,
        ).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = Request(
        url=url,
        data=body,
        headers=headers,
        method=method,
    )

    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            return decode_json(response.read())

    except HTTPError as error:
        error_body = error.read()

        try:
            error_data = decode_json(error_body)
            error_message = json.dumps(
                error_data,
                ensure_ascii=False,
            )
        except RuntimeError:
            error_message = error_body.decode(
                "utf-8",
                errors="replace",
            )

        raise RuntimeError(
            f"HTTP {error.code}：{error_message}"
        ) from error
    except URLError as error:
        raise RuntimeError(
            f"無法連線至中轉端：{error.reason}"
        ) from error


def choose_from_menu(
    title: str,
    items: dict[str, Any],
) -> str:
    """顯示設備或服務選單並回傳選到的名稱。"""
    if not items:
        raise RuntimeError(f"{title}沒有可選項目")

    item_names = list(items.keys())

    while True:
        print("")
        print("========================================")
        print(title)
        print("========================================")

        for index, name in enumerate(item_names, start=1):
            item = items[name]
            description = ""

            if isinstance(item, dict):
                if "ip" in item and "port" in item:
                    description = (
                        f"IP {item['ip']}，Port {item['port']}"
                    )
                else:
                    description = str(item.get("description", ""))

            suffix = f" - {description}" if description else ""
            print(f"{index}. {name}{suffix}")

        answer = input("請輸入編號：").strip()

        try:
            selected_index = int(answer) - 1
        except ValueError:
            print("請輸入選單中的數字")
            continue

        if 0 <= selected_index < len(item_names):
            return item_names[selected_index]

        print("選擇超出範圍")


def choose_service_menu(
    target: str,
    actions: dict[str, Any],
) -> tuple[str, str | None]:
    """選擇服務，也可以回到目標選單或結束整個程式。"""
    if not actions:
        raise RuntimeError(f"目標設備{target}沒有提供任何服務")

    action_names = list(actions.keys())
    back_number = len(action_names) + 1

    while True:
        print("")
        print("========================================")
        print(f"選擇接收端服務（目標：{target}）")
        print("========================================")

        for index, action_name in enumerate(action_names, start=1):
            service = actions[action_name]
            description = ""

            if isinstance(service, dict):
                description = str(service.get("description", ""))

            suffix = f" - {description}" if description else ""
            print(f"{index}. {action_name}{suffix}")

        print(f"{back_number}.重新選擇目標設備")
        print("0. 結束整個程式")

        answer = input("請輸入編號：").strip()

        try:
            selected_number = int(answer)
        except ValueError:
            print("請輸入選單中的數字")
            continue

        if selected_number == 0:
            return "exit", None

        if selected_number == back_number:
            return "back", None

        selected_index = selected_number - 1

        if 0 <= selected_index < len(action_names):
            return "action", action_names[selected_index]

        print("選擇超出範圍")


def choose_after_send_menu() -> str:
    """傳送完成後選擇返回服務、返回設備或結束程式。"""
    while True:
        print("")
        print("========================================")
        print("傳送完成後操作")
        print("========================================")
        print("1. 返回選擇接收端服務")
        print("2. 返回選擇目標設備")
        print("0. 結束整個程式")

        answer = input("請輸入編號：").strip()

        if answer == "1":
            return "service"
        if answer == "2":
            return "target"
        if answer == "0":
            return "exit"

        print("請輸入 0、1 或 2")


def parse_parameter_value(value: str, value_type: str) -> Any:
    """依服務規格把輸入文字轉成對應 JSON 型別。"""
    if value_type == "string":
        return value

    if value_type == "number":
        try:
            number = float(value)
        except ValueError as error:
            raise ValueError("必須輸入數字") from error

        if number.is_integer():
            return int(number)
        return number

    if value_type == "integer":
        try:
            return int(value)
        except ValueError as error:
            raise ValueError("必須輸入整數") from error

    if value_type == "boolean":
        normalized = value.lower()

        if normalized in {"true", "1", "yes", "y"}:
            return True
        if normalized in {"false", "0", "no", "n"}:
            return False

        raise ValueError("請輸入true或false")

    if value_type in {"object", "array"}:
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as error:
            raise ValueError("必須輸入有效JSON") from error

        if value_type == "object" and not isinstance(parsed, dict):
            raise ValueError("必須輸入JSON object")
        if value_type == "array" and not isinstance(parsed, list):
            raise ValueError("必須輸入JSON array")

        return parsed

    return value


def input_parameters(service: dict[str, Any]) -> dict[str, Any]:
    """依接收端公布的參數規格逐項詢問。"""
    specifications = service.get("parameters", {})

    if not isinstance(specifications, dict):
        raise RuntimeError("接收端回傳的parameters格式錯誤")

    parameters: dict[str, Any] = {}

    print("")
    print("請輸入動作參數")

    for parameter_name, specification in specifications.items():
        if not isinstance(specification, dict):
            raise RuntimeError(
                f"參數{parameter_name}的規格不正確"
            )

        value_type = str(specification.get("type", "string"))
        required = bool(specification.get("required", False))
        description = str(specification.get("description", ""))
        required_hint = "必填" if required else "可留空"

        while True:
            prompt = (
                f"{parameter_name} ({value_type}，{required_hint})"
            )

            if description:
                prompt += f" - {description}"

            value = input(f"{prompt}：").strip()

            if value == "":
                if required:
                    print("這個參數不能空白")
                    continue

                break

            try:
                parameters[parameter_name] = parse_parameter_value(
                    value,
                    value_type,
                )
                break
            except ValueError as error:
                print(error)

    return parameters


def print_json(title: str, data: Any) -> None:
    """用容易閱讀的方式顯示JSON。"""
    print("")
    print("========================================")
    print(title)
    print("========================================")
    print(json.dumps(data, ensure_ascii=False, indent=2))


def run_sender(
    gateway_ip: str,
    gateway_port: int,
    source_name: str,
) -> None:
    """查詢中轉端的設備及服務，建立JSON並傳送。"""
    gateway_base_url = f"http://{gateway_ip}:{gateway_port}"

    while True:
        devices_response = request_json(
            "GET",
            f"{gateway_base_url}/devices",
        )

        if not isinstance(devices_response, dict) or not isinstance(
            devices_response.get("devices"),
            dict,
        ):
            raise RuntimeError("中轉端回傳的設備清單格式不正確")

        target = choose_from_menu(
            "選擇目標設備",
            devices_response["devices"],
        )
        capabilities_response = request_json(
            "GET",
            f"{gateway_base_url}/capabilities/{target}",
        )

        if not isinstance(capabilities_response, dict) or not isinstance(
            capabilities_response.get("actions"),
            dict,
        ):
            raise RuntimeError("中轉端回傳的服務清單格式不正確")

        actions = capabilities_response["actions"]

        while True:
            menu_action, action = choose_service_menu(
                target,
                actions,
            )

            if menu_action == "exit":
                return

            if menu_action == "back":
                break

            if action is None:
                raise RuntimeError("服務選單沒有回傳有效action")

            parameters = input_parameters(actions[action])
            payload = {
                "source": source_name,
                "target": target,
                "action": action,
                "parameters": parameters,
            }

            print_json("準備傳送的JSON", payload)

            if input_yes_no("是否傳送這筆資料？",default=True):
                if get_mode() == "aesgcm":
                    request_id = uuid.uuid4().hex
                    encrypted_request = encrypt_json(
                        {"request_id": request_id, "data": payload},
                        purpose="sender-gateway-request",
                    )
                    encrypted_response = request_json(
                        "POST", f"{gateway_base_url}/transfer_encrypted", encrypted_request
                    )
                    try:
                        reply = decrypt_json(encrypted_response, purpose="gateway-sender-response")
                    except CryptoError as error:
                        raise RuntimeError(f"Gateway 加密回應驗證失敗：{error}") from error
                    if reply.get("request_id") != request_id or not isinstance(reply.get("data"), dict):
                        raise RuntimeError("Gateway 回應識別碼或資料格式錯誤")
                    result = reply["data"]
                    print_json("中轉端回傳結果（已解密）", result)
                else:
                    result = request_json("POST", f"{gateway_base_url}/transfer", payload)
                    print_json("中轉端回傳結果（明文）", result)

                next_menu = choose_after_send_menu()

                if next_menu == "service":
                    continue

                if next_menu == "target":
                    break

                return
            else:
                print("已取消這次傳送，返回接收端服務選單。")


# ==========================================================
# 啟動模式
# ==========================================================

def choose_mode() -> str:
    """未使用命令列指定模式時顯示選單。"""
    modes = {
        "1": "sender",
        "2": "receiver",
        "3": "both",
    }

    print("1. 只作為傳送端")
    print("2. 只作為接收端")
    print("3. 同時作為傳送端與接收端")

    while True:
        answer = input("請輸入模式編號：").strip()

        if answer in modes:
            return modes[answer]

        print("請輸入 1、2 或 3")


def parse_plugin_argument(value: str) -> list[str]:
    """將calculator,message轉成外掛名稱陣列。"""
    plugin_names = [
        name.strip()
        for name in value.split(",")
        if name.strip()
    ]

    if not plugin_names:
        raise RuntimeError("至少要指定一個外掛")

    if len(plugin_names) != len(set(plugin_names)):
        raise RuntimeError("外掛名稱不能重複")

    return plugin_names


def run_receiver(host: str, port: int) -> None:
    """在前景執行Receiver。"""
    uvicorn.run(
        app,
        host=host,
        port=port,
    )


def run_both(
    host: str,
    receiver_port: int,
    gateway_ip: str,
    gateway_port: int,
    source_name: str,
) -> None:
    """背景執行Receiver，前景顯示Sender選單。"""
    configuration = uvicorn.Config(
        app,
        host=host,
        port=receiver_port,
        log_level="info",
    )
    server = uvicorn.Server(configuration)
    server_thread = threading.Thread(
        target=server.run,
        name="device-node-receiver",
        daemon=True,
    )
    server_thread.start()

    for _ in range(100):
        if server.started:
            break
        if not server_thread.is_alive():
            raise RuntimeError(
                "Receiver啟動失敗，請檢查port是否被占用"
            )
        time.sleep(0.05)
    else:
        raise RuntimeError("等待Receiver啟動逾時")

    print(
        f"Receiver已在背景啟動：{host}:{receiver_port}"
    )

    try:
        run_sender(
            gateway_ip,
            gateway_port,
            source_name,
        )
    finally:
        print("正在停止背景Receiver...")
        server.should_exit = True
        server_thread.join(timeout=5)


def build_argument_parser() -> argparse.ArgumentParser:
    """建立命令列選項；全部選項都可以省略並改用互動輸入。"""
    parser = argparse.ArgumentParser(
        description="整合Sender、Receiver與外掛服務的設備節點",
    )
    parser.add_argument(
        "mode",
        nargs="?",
        choices=("sender", "receiver", "both"),
        help="執行模式",
    )
    parser.add_argument("--name", help="設備名稱")
    parser.add_argument(
        "--plugins",
        help="外掛名稱，多個使用逗號分隔",
    )
    parser.add_argument("--gateway-ip", help="中轉端IP")
    parser.add_argument(
        "--gateway-port",
        type=int,
        help="中轉端port",
    )
    parser.add_argument(
        "--receiver-port",
        type=int,
        help="本機Receiver port",
    )
    parser.add_argument(
        "--host",
        default="0.0.0.0",
        help="Receiver監聽位址，預設 0.0.0.0",
    )
    return parser


def main() -> None:
    """依模式載入外掛並啟動Sender、Receiver或兩者。"""
    global DEVICE_NAME

    arguments = build_argument_parser().parse_args()
    mode = arguments.mode or choose_mode()
    choose_mode_at_startup()
    setup_device_key()
    DEVICE_NAME = arguments.name or input_nonempty(
        "請輸入本機設備名稱",
        os.getenv("DEVICE_NAME", "device1"),
    )

    receiver_port = arguments.receiver_port
    gateway_ip = arguments.gateway_ip
    gateway_port = arguments.gateway_port

    if mode in {"receiver", "both"}:
        plugin_value = arguments.plugins or os.getenv("DEVICE_PLUGINS")
        plugin_names = (
            parse_plugin_argument(plugin_value)
            if plugin_value
            else input_plugin_names()
        )
        load_plugins(plugin_names)

        if receiver_port is None:
            environment_port = os.getenv("RECEIVER_PORT")

            try:
                default_receiver_port = (
                    int(environment_port)
                    if environment_port is not None
                    else DEFAULT_RECEIVER_PORT
                )
            except ValueError:
                default_receiver_port = DEFAULT_RECEIVER_PORT

            receiver_port = input_port(
                "請輸入本機Receiver port",
                default_receiver_port,
            )

        if not 1024 <= receiver_port <= 65535:
            raise RuntimeError(
                "Receiver port 必須介於1024到65535"
            )

        print("")
        print("已載入外掛：")

        for plugin in LOADED_PLUGINS:
            print(
                f"- {plugin['module']}：{plugin['description']}"
            )

        print("可執行動作：" + ", ".join(SERVICES.keys()))

    if mode in {"sender", "both"}:
        gateway_ip = gateway_ip or input_ipv4(
            "請輸入中轉端IP",
            os.getenv("GATEWAY_IP", DEFAULT_GATEWAY_IP),
        )

        if gateway_port is None:
            environment_port = os.getenv("GATEWAY_PORT")

            try:
                default_gateway_port = (
                    int(environment_port)
                    if environment_port is not None
                    else DEFAULT_GATEWAY_PORT
                )
            except ValueError:
                default_gateway_port = DEFAULT_GATEWAY_PORT

            gateway_port = input_port(
                "請輸入中轉端port",
                default_gateway_port,
            )

        if not 1024 <= gateway_port <= 65535:
            raise RuntimeError(
                "Gateway port必須介於1024到65535"
            )

    if mode == "sender":
        run_sender(gateway_ip, gateway_port, DEVICE_NAME)
        return

    if mode == "receiver":
        run_receiver(arguments.host, receiver_port)
        return

    run_both(
        arguments.host,
        receiver_port,
        gateway_ip,
        gateway_port,
        DEVICE_NAME,
    )


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, KeyboardInterrupt) as error:
        print(f"\n程式結束：{error}")



