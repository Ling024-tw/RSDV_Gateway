from typing import Any


PLUGIN_NAME = "calculator"
PLUGIN_DESCRIPTION = "數字計算功能"


def handle_calculate_sum(
    parameters: dict[str, Any],
) -> dict[str, Any]:
    """計算 a 與 b 的總和。"""
    a = parameters.get("a")
    b = parameters.get("b")

    if (
        isinstance(a, bool)
        or isinstance(b, bool)
        or not isinstance(a, (int, float))
        or not isinstance(b, (int, float))
    ):
        raise ValueError(
            "calculate_sum 需要數字參數 a 和 b"
        )

    return {
        "sum": a + b,
    }


def register() -> dict[str, dict[str, Any]]:
    """向 device_node.py 註冊這個外掛提供的服務。"""
    return {
        "calculate_sum": {
            "description": "計算兩個數字的總和",
            "parameters": {
                "a": {
                    "type": "number",
                    "required": True,
                    "description": "第一個數字",
                },
                "b": {
                    "type": "number",
                    "required": True,
                    "description": "第二個數字",
                },
            },
            "handler": handle_calculate_sum,
        }
    }
