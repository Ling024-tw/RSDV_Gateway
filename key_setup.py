"""Interactive key selection for the classroom RSDV AES-GCM gateway.

Gateway ALWAYS generates a new random 128-bit key each encrypted start.
Device Nodes can enter a new key (saved for next time) or reuse a saved key.
Saved Device Node key is sensitive and stored with file mode 0600.
"""
import os
import secrets
import sys
from getpass import getpass
from pathlib import Path

from crypto_utils import load_key
from transport_mode import get_mode

KEY_FILE_ENV = 'RSDV_DEVICE_KEY_FILE'


def _key_path() -> Path:
    # An explicit path override is useful for tests and custom deployments.
    return Path(os.environ.get(KEY_FILE_ENV, '~/.config/rsdv_gateway/device_aes_key')).expanduser()


def _validate_key(value: str) -> str:
    if len(value) not in (32, 64):
        raise ValueError('金鑰必須是 32 或 64 個十六進位字元')
    try:
        bytes.fromhex(value)
    except ValueError as e:
        raise ValueError('金鑰包含非十六進位字元') from e
    return value.lower()


def _save_key(value: str) -> None:
    """Store key privately for future Device Node startups; atomic replacement."""
    path = _key_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != 'nt':
        os.chmod(path.parent, 0o700)
    temporary = path.with_name(path.name + '.tmp-' + secrets.token_hex(8))
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='ascii') as stream:
            stream.write(value + '\n')
        os.replace(temporary, path)
        if os.name != 'nt':
            os.chmod(path, 0o600)
    finally:
        if temporary.exists():
            temporary.unlink()


def _load_saved_key() -> str:
    path = _key_path()
    if not path.is_file():
        raise RuntimeError('沒有找到上次保存的金鑰；請選擇 1 輸入新金鑰')
    if os.name != 'nt' and (path.stat().st_mode & 0o077):
        raise RuntimeError('舊金鑰檔案的權限過寬，請先執行 chmod 600 ' + str(path))
    return _validate_key(path.read_text(encoding='ascii').strip())


def _read_new_key() -> str:
    while True:
        try:
            candidate = getpass('請輸入 Gateway 本次顯示的 AES 金鑰（32 個十六進位字元）：').strip()
        except (EOFError, KeyboardInterrupt):
            raise RuntimeError('已取消輸入 AES 金鑰') from None
        try:
            return _validate_key(candidate)
        except ValueError as exc:
            print(f'金鑰無效：{exc}')


def setup_gateway_key() -> None:
    """Always rotate on encrypted Gateway startup, regardless of exported old key."""
    os.environ.pop('AES_KEY_HEX', None)
    if get_mode() == 'plaintext':
        print('明文模式：已清除目前進程的 AES 金鑰，不需要金鑰。')
        return
    new_key = secrets.token_hex(16)
    os.environ['AES_KEY_HEX'] = new_key
    load_key()
    print('\n===== Gateway 本次新金鑰 =====')
    print('已自動產生並套用新的 AES-128 主金鑰。')
    print('請將下列金鑰安全輸入到 Sender、Receiver 的「1. 輸入新金鑰」選項。')
    print('AES_KEY_HEX = ' + new_key)
    print('Gateway 不保存金鑰；每次重啟都會產生不同的金鑰。')


def setup_device_key() -> None:
    """Device Node: enter/store a new key or reuse locally stored key."""
    os.environ.pop('AES_KEY_HEX', None)
    if get_mode() == 'plaintext':
        print('明文模式：不需要金鑰。')
        return
    if not sys.stdin.isatty():
        raise RuntimeError('Device Node 的 AES 模式需要互動式輸入金鑰；不會自動退回明文')
    while True:
        print('\n===== Device Node AES 金鑰設定 =====')
        print('1. 輸入 Gateway 本次的新金鑰（預設，儲存供下次使用）')
        print('2. 沿用此設備上次保存的舊金鑰')
        try:
            choice = input('請選擇 [預設 1]：').strip()
        except (EOFError, KeyboardInterrupt):
            raise RuntimeError('已取消選擇 AES 金鑰') from None
        if choice in ('', '1'):
            key = _read_new_key()
            _save_key(key)
            os.environ['AES_KEY_HEX'] = key
            load_key()
            print('已套用新金鑰，並安全保存到本機，供下次選擇舊金鑰。')
            return
        if choice == '2':
            try:
                key = _load_saved_key()
            except (RuntimeError, ValueError, OSError) as error:
                print(f'無法使用舊金鑰：{error}')
                continue
            os.environ['AES_KEY_HEX'] = key
            load_key()
            print('已載入此設備上次保存的金鑰。')
            print('注意：Gateway 每次啟動都產生新金鑰；如果 Gateway 重啟過，請改選 1。')
            return
        print('請輸入 1 或 2')
