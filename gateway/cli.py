"""中轉端啟動時使用的互動式設定介面。"""

import os
import sys
from ipaddress import AddressValueError, IPv4Address

from gateway.device_registry import DeviceRegistry


def input_yes_no(prompt: str, default: bool = True) -> bool:
    """讀取 y/n；直接按 Enter 時採用預設值。"""
    default_hint = "Y/n" if default else "y/N"

    while True:
        answer = input(f"{prompt} [{default_hint}]：").strip().lower()

        if answer == "":
            return default
        if answer in {"y", "yes"}:
            return True
        if answer in {"n", "no"}:
            return False

        print("請輸入 y 或 n")


def choose_listen_port(
    service_name: str,
    environment_name: str,
    default: int,
) -> int:
    """從環境變數或互動輸入取得伺服器監聽 port。"""
    environment_value = os.getenv(environment_name)

    if environment_value is not None:
        try:
            port = int(environment_value)
        except ValueError as error:
            raise RuntimeError(
                f"{environment_name} 必須是整數"
            ) from error

        if not 1024 <= port <= 65535:
            raise RuntimeError(
                f"{environment_name} 必須介於 1024 到 65535"
            )

        print(f"{service_name}使用環境變數指定的 port：{port}")
        return port

    if not sys.stdin.isatty():
        print(f"非互動模式，{service_name}使用預設 port：{default}")
        return default

    while True:
        port_text = input(
            f"請輸入{service_name}監聽 port [預設 {default}]："
        ).strip()

        if port_text == "":
            return default

        try:
            port = int(port_text)
        except ValueError:
            print("Port 必須是整數")
            continue

        if 1024 <= port <= 65535:
            return port

        print("Port 必須介於 1024 到 65535")


def input_device_count() -> int:
    """輸入目標設備數量。"""
    while True:
        try:
            count = int(input("請輸入目標設備數量："))

            if count >= 1:
                return count

            print("設備數量至少要是 1")

        except ValueError:
            print("請輸入整數")


def input_ipv4(
    device_name: str,
    default: str | None = None,
) -> str:
    """輸入並檢查 IPv4 位址；修改時可沿用原值。"""
    while True:
        default_hint = f" [目前 {default}]" if default else ""
        ip_address = input(
            f"請輸入 {device_name} 的 IPv4 位址{default_hint}："
        ).strip()

        if ip_address == "" and default is not None:
            return default

        try:
            IPv4Address(ip_address)
            return ip_address

        except AddressValueError:
            print("IP 格式錯誤，例如：192.168.1.102")


def input_port(device_name: str, default: int = 8080) -> int:
    """輸入目標設備 port；直接按 Enter 採用預設值。"""
    while True:
        port_text = input(
            f"請輸入 {device_name} 的 port [目前/預設 {default}]："
        ).strip()

        if port_text == "":
            return default

        try:
            port = int(port_text)

            if 1 <= port <= 65535:
                return port

            print("Port 必須介於 1 到 65535")

        except ValueError:
            print("請輸入整數")


def normalize_api_path(api_path: str) -> str:
    """確保 API 路徑以 / 開頭。"""
    api_path = api_path.strip()

    if api_path == "":
        return "/api/receive"

    if not api_path.startswith("/"):
        return "/" + api_path

    return api_path


def input_api_path(
    device_name: str,
    default: str = "/api/receive",
) -> str:
    """輸入 API 路徑；直接按 Enter 採用目前或預設值。"""
    api_path = input(
        f"請輸入 {device_name} 的 API 路徑 "
        f"[目前/預設 {default}]："
    ).strip()

    if api_path == "":
        return default

    return normalize_api_path(api_path)


def display_devices(
    registry: DeviceRegistry,
    title: str,
) -> None:
    """顯示目前的目標設備設定。"""
    print("")
    print("========================================")
    print(title)
    print("========================================")

    for name in registry.names():
        print(f"{name} -> {registry.build_receive_url(name)}")

    print("")


def input_device_name(
    registry: DeviceRegistry,
    prompt: str = "請輸入設備名稱，例如 raspberrypi_2",
    default: str | None = None,
    current_name: str | None = None,
) -> str:
    """輸入不重複的設備名稱。"""
    while True:
        default_hint = f" [目前 {default}]" if default else ""
        device_name = input(f"{prompt}{default_hint}：").strip()

        if device_name == "" and default is not None:
            device_name = default

        if not device_name:
            print("設備名稱不能空白")
            continue

        if registry.get(device_name) is not None and device_name != current_name:
            print("設備名稱不能重複")
            continue

        return device_name


def add_device(
    registry: DeviceRegistry,
    index: int | None = None,
) -> None:
    """新增一台目標設備。"""
    print("")

    if index is None:
        print("新增目標設備")
    else:
        print(f"設定第 {index} 台目標設備")

    device_name = input_device_name(registry)
    ip_address = input_ipv4(device_name)
    port = input_port(device_name)
    api_path = input_api_path(device_name)

    registry.set_device(
        device_name,
        {
            "ip": ip_address,
            "port": port,
            "api_path": api_path,
        },
    )


def configure_devices(registry: DeviceRegistry) -> None:
    """建立一份全新的目標設備設定。"""
    registry.clear()

    print("")
    print("========================================")
    print("建立新的目標設備設定")
    print("========================================")

    device_count = input_device_count()

    for index in range(1, device_count + 1):
        add_device(registry, index)


def select_device(
    registry: DeviceRegistry,
    action: str,
) -> str:
    """以編號選擇要修改或刪除的設備。"""
    names = registry.names()

    print("")

    for index, name in enumerate(names, start=1):
        print(f"{index}. {name} -> {registry.build_receive_url(name)}")

    while True:
        try:
            selected = int(input(f"請選擇要{action}的設備編號："))

            if 1 <= selected <= len(names):
                return names[selected - 1]

            print("設備編號超出範圍")

        except ValueError:
            print("請輸入整數")


def edit_device(registry: DeviceRegistry) -> None:
    """修改一台既有設備，空白欄位會沿用原設定。"""
    old_name = select_device(registry, "修改")
    old_config = registry.get(old_name)

    if old_config is None:
        raise RuntimeError(f"找不到要修改的設備：{old_name}")

    print("")
    print("直接按 Enter 可沿用目前的欄位內容")

    new_name = input_device_name(
        registry,
        default=old_name,
        current_name=old_name,
    )
    new_config = {
        "ip": input_ipv4(new_name, default=old_config["ip"]),
        "port": input_port(new_name, default=old_config["port"]),
        "api_path": input_api_path(
            new_name,
            default=old_config["api_path"],
        ),
    }

    if new_name != old_name:
        registry.remove_device(old_name)

    registry.set_device(new_name, new_config)
    print(f"已修改設備：{new_name}")


def remove_device(registry: DeviceRegistry) -> None:
    """刪除一台既有設備，但至少保留一台。"""
    if len(registry.get_all()) <= 1:
        print("至少必須保留一台目標設備，無法刪除。")
        return

    device_name = select_device(registry, "刪除")

    if input_yes_no(f"確定要刪除 {device_name}？", default=False):
        registry.remove_device(device_name)
        print(f"已刪除設備：{device_name}")
    else:
        print("已取消刪除")


def modify_devices(registry: DeviceRegistry) -> bool:
    """修改舊設定；True 表示保存，False 表示取消。"""
    original_config = registry.snapshot()

    while True:
        display_devices(
            registry,
            "目前正在修改的目標設備設定",
        )
        print("1. 修改既有設備")
        print("2. 新增設備")
        print("3. 刪除設備")
        print("4. 保存修改並啟動")
        print("5. 取消修改並沿用原設定")

        choice = input("請選擇操作 [1-5]：").strip()

        if choice == "1":
            edit_device(registry)
        elif choice == "2":
            add_device(registry)
        elif choice == "3":
            remove_device(registry)
        elif choice == "4":
            return True
        elif choice == "5":
            registry.restore(original_config)
            return False
        else:
            print("請輸入 1 到 5")


def input_startup_choice() -> str:
    """選擇沿用、修改或建立新設定。"""
    print("1. 沿用舊設定")
    print("2. 修改舊設定")
    print("3. 使用新設定")

    while True:
        choice = input("請選擇啟動方式 [1-3]：").strip()

        if choice in {"1", "2", "3"}:
            return choice

        print("請輸入 1、2 或 3")


def prepare_device_settings(registry: DeviceRegistry) -> None:
    """啟動時選擇沿用、修改或建立全新設備設定。"""
    if registry.config_file.exists():
        try:
            registry.load()
        except RuntimeError as error:
            print(error)
            print("設定檔無效，請重新建立設備設定。")
            configure_devices(registry)
            registry.save()
            display_devices(registry, "新的目標設備設定")
            return

        display_devices(registry, "找到已儲存的目標設備設定")
        choice = input_startup_choice()

        if choice == "1":
            print("已套用儲存的設備設定")
            return

        if choice == "2":
            if modify_devices(registry):
                registry.save()
                display_devices(registry, "修改後的目標設備設定")
            else:
                print("已取消修改並沿用舊設定")
            return

        configure_devices(registry)
        registry.save()
        display_devices(registry, "新的目標設備設定")
        return

    print(f"找不到設備設定檔：{registry.config_file}")
    configure_devices(registry)
    registry.save()
    display_devices(registry, "新的目標設備設定")

