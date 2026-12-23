"""中轉端向目標設備查詢服務及轉送訊息的 HTTP 功能。"""

from typing import Any

import httpx


RECEIVER_TIMEOUT = 5.0


class InvalidReceiverResponse(ValueError):
    """接收端雖有回應，但內容不是中轉端預期的格式。"""


async def query_capabilities(url: str) -> dict[str, Any]:
    """向目標設備查詢它所提供的服務。"""
    async with httpx.AsyncClient(timeout=RECEIVER_TIMEOUT) as client:
        response = await client.get(url)
        response.raise_for_status()

    try:
        capabilities: Any = response.json()
    except ValueError as error:
        raise InvalidReceiverResponse(
            "接收端沒有回傳有效的服務 JSON"
        ) from error

    if (
        not isinstance(capabilities, dict)
        or not isinstance(capabilities.get("actions"), dict)
    ):
        raise InvalidReceiverResponse(
            "接收端回傳的服務格式不正確"
        )

    return capabilities


async def forward_message(
    url: str,
    payload: dict[str, Any],
) -> Any:
    """將來源端 JSON 轉送至目標設備並解析回應。"""
    async with httpx.AsyncClient(timeout=RECEIVER_TIMEOUT) as client:
        response = await client.post(url, json=payload)
        response.raise_for_status()

    try:
        return response.json()
    except ValueError:
        return response.text



async def forward_encrypted(url: str, envelope: dict[str, Any]) -> Any:
    """Send envelope to receiver's encrypted endpoint, keeping existing APIs intact."""
    from urllib.parse import urlsplit, urlunsplit
    parts = urlsplit(url)
    encrypted_url = urlunsplit((parts.scheme, parts.netloc, "/api/receive_encrypted", "", ""))
    return await forward_message(encrypted_url, envelope)
