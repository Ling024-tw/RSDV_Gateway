"""Choose one consistent transport mode on Sender, Gateway and Receiver.

AES-GCM is the safe default. Plaintext mode is ONLY for an isolated lab demonstration.
"""
import os
import sys

MODES = {"aesgcm", "plaintext"}


def get_mode() -> str:
    mode = os.environ.get("TRANSPORT_MODE", "aesgcm").strip().lower()
    if mode not in MODES:
        raise RuntimeError("TRANSPORT_MODE 只能是 aesgcm 或 plaintext")
    return mode


def choose_mode_at_startup() -> str:
    """Always ask interactive users; headless automation may use TRANSPORT_MODE."""
    if sys.stdin.isatty():
        while True:
            print("\n===== 傳輸加密設定 =====")
            print("1. AES-GCM 加密（預設）")
            print("2. 不加密（僅適用隔離測試環境）")
            try:
                answer = input("請選擇 [預設 1]：").strip()
            except (EOFError, KeyboardInterrupt):
                raise RuntimeError("已取消選擇加密模式") from None
            if answer in {"", "1"}:
                mode = "aesgcm"
                break
            if answer == "2":
                mode = "plaintext"
                break
            print("請輸入 1 或 2")
    else:
        mode = get_mode()
    os.environ["TRANSPORT_MODE"] = mode
    print(f"目前傳輸模式：{'AES-GCM 加密' if mode == 'aesgcm' else '明文（不加密）'}")
    return mode
