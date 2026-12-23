"""AES-GCM wire format shared by gateway and receivers.

Wire format: version, algorithm, nonce, ciphertext, tag (all binary as base64).
The 16-byte GCM tag is split from cryptography's ciphertext||tag output.
"""
import base64
import binascii
import json
import os
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes

PURPOSES = {
    "sender-gateway-request", "gateway-sender-response",
    "gateway-receiver-request", "receiver-gateway-response",
}


def _context_key(master: bytes, purpose: str | None) -> bytes:
    if purpose is None:
        return master  # historical utility compatibility; not used by protected API
    if purpose not in PURPOSES:
        raise CryptoError("不支援的加密傳輸用途")
    return HKDF(algorithm=hashes.SHA256(), length=len(master),
                salt=b"KV260 AES-GCM demo protocol v2", info=purpose.encode("ascii")).derive(master)


MAX_PLAINTEXT_BYTES = 1024 * 1024  # classroom API demo, prevent oversized requests


class CryptoError(ValueError):
    """Invalid ciphertext, incorrect key or invalid input."""


def load_key() -> bytes:
    value = os.environ.get("AES_KEY_HEX", "").strip()
    if not value:
        raise RuntimeError("請先設定 AES_KEY_HEX（32 或 64 個十六進位字元）")
    try:
        key = bytes.fromhex(value)
    except ValueError as exc:
        raise RuntimeError("AES_KEY_HEX 必須是十六進位字串") from exc
    if len(key) not in (16, 32):
        raise RuntimeError("AES_KEY_HEX 必須為 16 或 32 bytes（AES-128 / AES-256）")
    return key


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _decode(text: Any, name: str) -> bytes:
    if not isinstance(text, str):
        raise CryptoError(f"{name} 欄位格式錯誤")
    try:
        return base64.b64decode(text, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise CryptoError(f"{name} 不是有效 Base64") from exc


def encrypt_json(payload: dict[str, Any], key: bytes | None = None, *, purpose: str | None = None) -> dict[str, Any]:
    key = key if key is not None else load_key()
    plain = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(plain) > MAX_PLAINTEXT_BYTES:
        raise CryptoError("JSON 資料超過大小限制")
    nonce = os.urandom(12)  # 96-bit random nonce; never reuse for a key
    key = _context_key(key, purpose)
    data = AESGCM(key).encrypt(nonce, plain, purpose.encode("ascii") if purpose else None)
    return {"version": 1, "algorithm": f"AES-{len(key)*8}-GCM", "nonce": _b64(nonce),
            "ciphertext": _b64(data[:-16]), "tag": _b64(data[-16:])}


def decrypt_json(envelope: dict[str, Any], key: bytes | None = None, *, purpose: str | None = None) -> dict[str, Any]:
    key = key if key is not None else load_key()
    if not isinstance(envelope, dict) or set(envelope) != {"version", "algorithm", "nonce", "ciphertext", "tag"}:
        raise CryptoError("加密封包欄位不正確")
    if envelope["version"] != 1 or envelope["algorithm"] != f"AES-{len(key)*8}-GCM":
        raise CryptoError("加密封包版本或演算法不一致")
    nonce = _decode(envelope["nonce"], "nonce")
    cipher = _decode(envelope["ciphertext"], "ciphertext")
    tag = _decode(envelope["tag"], "tag")
    if len(nonce) != 12 or len(tag) != 16 or len(cipher) > MAX_PLAINTEXT_BYTES:
        raise CryptoError("Nonce、Tag 或資料長度不正確")
    key = _context_key(key, purpose)
    try:
        plain = AESGCM(key).decrypt(nonce, cipher + tag, purpose.encode("ascii") if purpose else None)
    except InvalidTag as exc:
        raise CryptoError("驗證失敗：密文遭竄改或金鑰不一致") from exc
    try:
        obj = json.loads(plain.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CryptoError("解密結果不是有效 JSON") from exc
    if not isinstance(obj, dict):
        raise CryptoError("解密結果不是 JSON object")
    return obj
