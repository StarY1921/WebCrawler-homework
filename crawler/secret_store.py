"""本机密钥存储：Windows 用 DPAPI 加密，避免 API Key 明文落盘。

DPAPI（CryptProtectData）把密钥绑定到当前 Windows 用户：同一台机器上的
其他账户无法解密，把 settings.json 拷到别的电脑也解不开。非 Windows 环境
仅用于测试，会退化成 base64 —— 这不是加密，不要在生产环境依赖它。
"""

from __future__ import annotations

import base64
import ctypes
import sys
from ctypes import wintypes
from typing import Optional

_DPAPI_PREFIX = "dpapi:"
_B64_PREFIX = "b64:"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi(data: bytes, protect: bool) -> Optional[bytes]:
    if sys.platform != "win32":
        return None
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        buffer = ctypes.create_string_buffer(data)
        in_blob = _DataBlob(
            len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))
        )
        out_blob = _DataBlob()
        if protect:
            ok = crypt32.CryptProtectData(
                ctypes.byref(in_blob), None, None, None, None,
                _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
            )
        else:
            ok = crypt32.CryptUnprotectData(
                ctypes.byref(in_blob), None, None, None, None,
                _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
            )
        if not ok:
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))
    except Exception:  # noqa: BLE001 - 加密不可用时交给调用方降级
        return None


def protect(text: str) -> str:
    """把明文密钥变成可写入 JSON 的字符串；空值保持空。"""
    value = str(text or "")
    if not value:
        return ""
    blob = _dpapi(value.encode("utf-8"), True)
    if blob:
        return _DPAPI_PREFIX + base64.b64encode(blob).decode("ascii")
    return _B64_PREFIX + base64.b64encode(value.encode("utf-8")).decode("ascii")


def unprotect(value: str) -> str:
    """还原密钥；格式不认识或解密失败时返回空串，不抛异常。"""
    raw = str(value or "")
    if raw.startswith(_DPAPI_PREFIX):
        try:
            blob = base64.b64decode(raw[len(_DPAPI_PREFIX):])
        except (ValueError, TypeError):
            return ""
        data = _dpapi(blob, False)
        return data.decode("utf-8", errors="replace") if data else ""
    if raw.startswith(_B64_PREFIX):
        try:
            return base64.b64decode(raw[len(_B64_PREFIX):]).decode(
                "utf-8", errors="replace"
            )
        except (ValueError, TypeError):
            return ""
    return ""
