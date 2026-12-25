"""pytest -q test_demo.py; four encrypted directions and negative tests."""
import base64
import uuid

import pytest
from fastapi.testclient import TestClient

import device_node
from crypto_utils import CryptoError, decrypt_json, encrypt_json
from gateway.app import create_app
from gateway.device_registry import DeviceRegistry
import gateway.routes as routes

TEST_KEY = bytes(range(16))


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    monkeypatch.setenv("AES_KEY_HEX", TEST_KEY.hex())
    monkeypatch.delenv("ALLOW_LEGACY_TRANSFER", raising=False)
    monkeypatch.delenv("TRANSPORT_MODE", raising=False)
    monkeypatch.delenv("ALLOW_PLAINTEXT_RECEIVE", raising=False)
    device_node.DEVICE_NAME = "pi1"
    device_node.load_plugins(["calculator", "message"])
    device_node.SEEN_NONCES.clear()
    routes._SEEN_REQUESTS.clear()


def test_key_separation_round_trip_and_tampering():
    data = {"message": "中文 Hello"}
    request = encrypt_json(data, purpose="sender-gateway-request")
    another = encrypt_json(data, purpose="sender-gateway-request")
    assert request["nonce"] != another["nonce"]
    assert decrypt_json(request, purpose="sender-gateway-request") == data
    with pytest.raises(CryptoError):
        decrypt_json(request, purpose="gateway-sender-response")
    corrupted = dict(request)
    raw = bytearray(base64.b64decode(corrupted["ciphertext"]))
    raw[0] ^= 1
    corrupted["ciphertext"] = base64.b64encode(raw).decode()
    with pytest.raises(CryptoError):
        decrypt_json(corrupted, purpose="sender-gateway-request")
    with pytest.raises(CryptoError):
        decrypt_json(request, key=bytes(range(1, 17)), purpose="sender-gateway-request")


def test_receiver_encrypted_request_and_encrypted_response():
    client = TestClient(device_node.app)
    msg = {"source": "sender1", "target": "pi1", "action": "calculate_sum", "parameters": {"a": 10, "b": 20}}
    env = encrypt_json(msg, purpose="gateway-receiver-request")
    response = client.post("/api/receive_encrypted", json=env)
    assert response.status_code == 200, response.text
    assert "sum" not in response.text and "received_data" not in response.text
    data = decrypt_json(response.json(), purpose="receiver-gateway-response")
    assert data["request_nonce"] == env["nonce"]
    assert data["data"]["result"]["sum"] == 30
    assert client.post("/api/receive_encrypted", json=env).status_code == 409
    tampered = encrypt_json(msg, purpose="gateway-receiver-request")
    tampered["tag"] = base64.b64encode(bytes(16)).decode()
    assert client.post("/api/receive_encrypted", json=tampered).status_code == 400


def test_four_encrypted_directions_end_to_end(tmp_path, monkeypatch):
    registry = DeviceRegistry(tmp_path / "devices.json")
    registry.set_device("pi1", {"ip": "127.0.0.1", "port": 8080, "api_path": "/api/receive"})
    app = create_app(registry)
    receiver = TestClient(device_node.app)

    async def fake_capabilities(url):
        return receiver.get("/api/capabilities").json()

    async def fake_encrypted(url, envelope):
        assert url.endswith("/api/receive")
        assert "action" not in envelope
        response = receiver.post("/api/receive_encrypted", json=envelope)
        response.raise_for_status()
        assert "sum" not in response.text
        return response.json()

    monkeypatch.setattr(routes, "query_capabilities", fake_capabilities)
    monkeypatch.setattr(routes, "forward_encrypted", fake_encrypted)
    gateway = TestClient(app)
    assert "pi1" in gateway.get("/devices").json()["devices"]
    assert "calculate_sum" in gateway.get("/capabilities/pi1").json()["actions"]

    uid = uuid.uuid4().hex
    command = {"source": "sender1", "target": "pi1", "action": "calculate_sum", "parameters": {"a": 4, "b": 7}}
    encrypted = encrypt_json({"request_id": uid, "data": command}, purpose="sender-gateway-request")
    response = gateway.post("/transfer_encrypted", json=encrypted)
    assert response.status_code == 200, response.text
    assert '"sum"' not in response.text and '"action"' not in response.text
    result = decrypt_json(response.json(), purpose="gateway-sender-response")
    assert result["request_id"] == uid
    assert result["data"]["result"]["sum"] == 11
    assert gateway.post("/transfer_encrypted", json=encrypted).status_code == 409
    assert gateway.post("/transfer", json=command).status_code == 403


def test_gateway_invalid_sender_envelope(tmp_path):
    app = create_app(DeviceRegistry(tmp_path / "devices.json"))
    client = TestClient(app)
    wrong_purpose = encrypt_json({"request_id": uuid.uuid4().hex, "data": {}}, purpose="gateway-receiver-request")
    assert client.post("/transfer_encrypted", json=wrong_purpose).status_code == 400


def test_plaintext_receiver_disabled_by_default():
    c = TestClient(device_node.app)
    r = c.post("/api/receive", json={"source":"a", "target":"pi1", "action":"calculate_sum", "parameters":{"a":1,"b":2}})
    assert r.status_code == 403


def test_plaintext_mode_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("TRANSPORT_MODE", "plaintext")
    registry = DeviceRegistry(tmp_path / "devices.json")
    registry.set_device("pi1", {"ip": "127.0.0.1", "port": 8080, "api_path": "/api/receive"})
    receiver = TestClient(device_node.app)

    async def fake_forward(url, payload):
        assert url.endswith("/api/receive")
        resp = receiver.post("/api/receive", json=payload)
        resp.raise_for_status()
        return resp.json()

    monkeypatch.setattr(routes, "forward_message", fake_forward)
    gateway = TestClient(create_app(registry))
    command = {"source":"sender1", "target":"pi1", "action":"calculate_sum", "parameters":{"a":3,"b":5}}
    response = gateway.post("/transfer", json=command)
    assert response.status_code == 200, response.text
    assert response.json()["result"]["sum"] == 8
    assert gateway.post("/transfer_encrypted", json={}).status_code == 403
    assert receiver.post("/api/receive_encrypted", json={}).status_code == 403


def test_encrypted_mode_is_default_and_no_plaintext_fallback():
    assert TestClient(device_node.app).post("/api/receive", json={"source":"a", "target":"pi1", "action":"calculate_sum", "parameters":{"a":1,"b":2}}).status_code == 403


def test_gateway_always_rotates_even_with_old_env(monkeypatch):
    import key_setup
    monkeypatch.setenv("TRANSPORT_MODE", "aesgcm")
    monkeypatch.setenv("AES_KEY_HEX", "01" * 16)
    monkeypatch.setattr(key_setup.secrets, "token_hex", lambda n: "ab" * n)
    key_setup.setup_gateway_key()
    assert key_setup.load_key() == bytes.fromhex("ab" * 16)


def test_gateway_auto_rotates_each_start(monkeypatch):
    import key_setup
    monkeypatch.setenv("TRANSPORT_MODE", "aesgcm")
    keys = iter(["11" * 16, "22" * 16])
    monkeypatch.setattr(key_setup.secrets, "token_hex", lambda n: next(keys))
    key_setup.setup_gateway_key()
    first = key_setup.load_key()
    key_setup.setup_gateway_key()
    assert first != key_setup.load_key()


def test_device_new_key_saved_then_reused(monkeypatch, tmp_path):
    import key_setup
    file = tmp_path / "private" / "device_aes_key"
    monkeypatch.setenv("RSDV_DEVICE_KEY_FILE", str(file))
    monkeypatch.setenv("TRANSPORT_MODE", "aesgcm")
    monkeypatch.setattr(key_setup.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": "1")
    monkeypatch.setattr(key_setup, "getpass", lambda prompt="": "01" * 16)
    key_setup.setup_device_key()
    assert key_setup.load_key() == bytes.fromhex("01" * 16)
    assert file.read_text().strip() == "01" * 16
    if key_setup.os.name != "nt":
        assert file.stat().st_mode & 0o777 == 0o600
    monkeypatch.setattr("builtins.input", lambda prompt="": "2")
    monkeypatch.setattr(key_setup, "getpass", lambda prompt="": (_ for _ in ()).throw(AssertionError("should not prompt")))
    key_setup.setup_device_key()
    assert key_setup.load_key() == bytes.fromhex("01" * 16)


def test_plaintext_requires_no_key(monkeypatch):
    import key_setup
    monkeypatch.setenv("TRANSPORT_MODE", "plaintext")
    monkeypatch.setenv("AES_KEY_HEX", "INVALID")
    key_setup.setup_gateway_key()
    assert "AES_KEY_HEX" not in __import__("os").environ
    key_setup.setup_device_key()


def test_no_key_fallback_in_noninteractive_device(monkeypatch):
    import key_setup
    monkeypatch.setenv("TRANSPORT_MODE", "aesgcm")
    monkeypatch.setenv("AES_KEY_HEX", "01" * 16)
    monkeypatch.setattr(key_setup.sys.stdin, "isatty", lambda: False)
    with pytest.raises(RuntimeError):
        key_setup.setup_device_key()
    assert "AES_KEY_HEX" not in __import__("os").environ
