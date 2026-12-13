"""DPAPI 凭据载体读取（仅 Windows 本地开发使用）。

设计目的：
凭据不落到任何明文文件（含 .env），而是保存在 Windows DPAPI（CurrentUser 作用域）加密的
单个密文中。运行时在内存里解密，交给配置模块；环境变量（Docker/服务器注入）优先级更高。
"""

import ctypes
import json
import os
import sys
from ctypes import wintypes
from pathlib import Path

# 载体路径：可用 DPAPI_SECRETS_PATH 覆盖，默认用户配置目录下的 stage0-secrets.dat
_DEFAULT_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "fastapi-user-api"
DEFAULT_CARRIER = _DEFAULT_DIR / "stage0-secrets.dat"

# 载体中允许被读取的字段（其余字段忽略，避免把无关内容带进配置）
_ALLOWED_KEYS = ("secret_key", "db_password", "deepseek_api_key")


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _carrier_path() -> Path:
    override = os.environ.get("DPAPI_SECRETS_PATH")
    return Path(override) if override else DEFAULT_CARRIER


def _unprotect(raw: bytes) -> bytes:
    """调用 CryptUnprotectData 解密（CurrentUser 作用域）。"""
    buf_in = ctypes.create_string_buffer(raw, len(raw))
    blob_in = _DataBlob(len(raw), ctypes.cast(buf_in, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DataBlob()

    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    )
    if not ok:
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def load_dpapi_secrets(path: Path | None = None) -> dict[str, str]:
    """返回载体中的敏感配置；不可用（非 Windows / 文件缺失 / 解密失败）时返回空字典。"""
    if sys.platform != "win32":
        return {}
    carrier = Path(path) if path else _carrier_path()
    if not carrier.exists():
        return {}
    try:
        parsed = json.loads(_unprotect(carrier.read_bytes()).decode("utf-8"))
    except Exception:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {k: parsed[k] for k in _ALLOWED_KEYS if isinstance(parsed.get(k), str)}
