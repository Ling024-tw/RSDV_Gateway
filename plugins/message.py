from typing import Any


PLUGIN_NAME = "message"
PLUGIN_DESCRIPTION = "文字訊息處理功能"


def handle_send_message(
    parameters: dict[str, Any],
) -> dict[str, Any]:
    """接收文字、計算長度並轉換成大寫。"""
    text = parameters.get("message")

    if not isinstance(text, str) or not text.strip():
        raise ValueError(
            "send_message 需要非空白的 message 文字參數"
        )

    return {
        "message_length": len(text),
        "processed_message": text.upper(),
    }


def register() -> dict[str, dict[str, Any]]:
    """向 device_node.py 註冊這個外掛提供的服務。"""
    return {
        "send_message": {
            "description": "接收文字並轉成大寫",
            "parameters": {
                "message": {
                    "type": "string",
                    "required": True,
                    "description": "要處理的文字",
                },
            },
            "handler": handle_send_message,
        }
    }
