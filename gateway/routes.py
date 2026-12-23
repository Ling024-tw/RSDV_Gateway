"""Ubuntu 中轉端提供給來源設備使用的 Web API 路由。"""

from typing import Any
from collections import OrderedDict
from threading import Lock
import os

from crypto_utils import encrypt_json, decrypt_json, CryptoError
from transport_mode import get_mode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.encoders import jsonable_encoder

from gateway.device_registry import DeviceRegistry
from gateway.forwarding import (
    InvalidReceiverResponse,
    forward_message,
    forward_encrypted,
    query_capabilities,
)
from gateway.schemas import TransferMessage
from pydantic import ValidationError


router = APIRouter()


def get_registry(request: Request) -> DeviceRegistry:
    """從 FastAPI application state 取得共用設備設定。"""
    registry: DeviceRegistry = request.app.state.device_registry
    return registry


@router.get("/devices")
async def get_devices(request: Request):
    """查看目前已套用的目標設備。"""
    registry = get_registry(request)

    return {
        "devices": {
            name: {
                **config,
                "url": registry.build_receive_url(name),
            }
            for name, config in registry.get_all().items()
        }
    }


@router.get("/capabilities/{target}")
async def get_capabilities(target: str, request: Request):
    """代替來源端向指定接收端查詢支援的服務。"""
    registry = get_registry(request)
    capabilities_url = registry.build_capabilities_url(target)

    if capabilities_url is None:
        raise HTTPException(
            status_code=404,
            detail={
                "message": "找不到指定設備",
                "target": target,
                "available_devices": registry.names(),
            },
        )

    try:
        capabilities = await query_capabilities(capabilities_url)

    except httpx.RequestError as error:
        raise HTTPException(
            status_code=502,
            detail=f"無法向 {target} 查詢服務：{error}",
        ) from error

    except httpx.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail={
                "message": f"{target} 的服務查詢發生錯誤",
                "status_code": error.response.status_code,
                "response": error.response.text,
            },
        ) from error

    except InvalidReceiverResponse as error:
        raise HTTPException(
            status_code=502,
            detail=f"{target}：{error}",
        ) from error

    return {
        "target": target,
        "actions": capabilities["actions"],
    }


# Replay detection for sender -> gateway, scoped to one Gateway process.
# For a multi-worker deployment replace this with durable/shared replay storage.
_SEEN_REQUESTS: OrderedDict[str, None] = OrderedDict()
_SEEN_LOCK = Lock()


def _reject_replay(nonce: str) -> None:
    with _SEEN_LOCK:
        if nonce in _SEEN_REQUESTS:
            raise HTTPException(status_code=409, detail="重複加密請求")
        _SEEN_REQUESTS[nonce] = None
        if len(_SEEN_REQUESTS) > 10000:
            _SEEN_REQUESTS.popitem(last=False)


async def _perform_transfer(message: TransferMessage, request: Request) -> dict[str, Any]:
    registry = get_registry(request)
    target_url = registry.build_receive_url(message.target)
    if target_url is None:
        raise HTTPException(status_code=404, detail="找不到指定設備")
    payload = jsonable_encoder(message)
    try:
        if get_mode() == "aesgcm":
            envelope = encrypt_json(payload, purpose="gateway-receiver-request")
            encrypted_response = await forward_encrypted(target_url, envelope)
            device_reply = decrypt_json(encrypted_response, purpose="receiver-gateway-response")
            if device_reply.get("request_nonce") != envelope["nonce"]:
                raise CryptoError("Receiver 回應與原請求不相符")
            device_response = device_reply.get("data")
            if not isinstance(device_response, dict):
                raise CryptoError("Receiver 解密回應格式錯誤")
        else:
            device_response = await forward_message(target_url, payload)
            if not isinstance(device_response, dict):
                raise ValueError("Receiver 明文回應格式錯誤")
    except (RuntimeError, CryptoError, ValueError) as error:
        raise HTTPException(status_code=502, detail=f"加密轉送或驗證失敗：{error}") from error
    except httpx.RequestError as error:
        raise HTTPException(status_code=502, detail=f"無法連線目標設備：{error}") from error
    except httpx.HTTPStatusError as error:
        raise HTTPException(status_code=502, detail={
            "message": "接收端回應錯誤", "status_code": error.response.status_code
        }) from error

    return {
        "success": True, "source": message.source, "target": message.target,
        "action": message.action, "processed": device_response.get("processed", False),
        "result": device_response.get("result"),
        "message": device_response.get("message", "接收端已完成處理"),
    }


@router.post("/transfer_encrypted")
async def transfer_encrypted(envelope: dict[str, Any], request: Request):
    if get_mode() != "aesgcm":
        raise HTTPException(status_code=403, detail="Gateway 目前為明文模式，請使用 /transfer")
    # The client message never arrives as plaintext on the wire.
    try:
        payload = decrypt_json(envelope, purpose="sender-gateway-request")
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except CryptoError as error:
        raise HTTPException(status_code=400, detail="加密請求驗證失敗") from error

    _reject_replay(envelope["nonce"])
    request_id = payload.get("request_id")
    if not isinstance(request_id, str) or len(request_id) != 32 or not isinstance(payload.get("data"), dict):
        raise HTTPException(status_code=422, detail="加密請求資料格式錯誤")
    try:
        message = TransferMessage.model_validate(payload["data"])
    except ValidationError as error:
        raise HTTPException(status_code=422, detail="解密後指令格式錯誤") from error
    result = await _perform_transfer(message, request)
    return encrypt_json({"request_id": request_id, "data": result}, purpose="gateway-sender-response")


@router.post("/transfer")
async def transfer(message: TransferMessage, request: Request):
    # Do not silently fall back to plaintext Sender -> Gateway.
    if get_mode() != "plaintext":
        raise HTTPException(status_code=403, detail="Gateway 為加密模式，請使用 /transfer_encrypted")
    return await _perform_transfer(message, request)
