"""Windows endpoint-volume executor (IAudioEndpointVolume via ctypes).

No third-party dependency.  ``mode=fake`` uses a JSON file so tests/demos can
run without touching the real speaker.  Any COM failure is reported as a
failed tool result — never as a fake success.
"""

from __future__ import annotations

import ctypes
import json
import os
import uuid
from ctypes import POINTER, byref, c_float, c_uint, c_uint32, c_uint16, c_ulonglong, c_void_p

HRESULT = ctypes.c_long


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def parse(cls, value: str) -> "GUID":
        data = uuid.UUID(value)
        guid = cls()
        guid.Data1 = data.time_low
        guid.Data2 = data.time_mid
        guid.Data3 = data.time_hi_version
        guid.Data4 = (ctypes.c_ubyte * 8)(*data.bytes[8:])
        return guid


CLSID_MMDEVICE_ENUMERATOR = GUID.parse("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_IMMDEVICE_ENUMERATOR = GUID.parse("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_IAUDIOENDPOINTVOLUME = GUID.parse("5CDF2C82-841E-4546-9722-0CF74078229A")
CLSCTX_INPROC_SERVER = 1


def _method(pointer, index, restype, *argtypes):
    table = ctypes.cast(pointer, POINTER(POINTER(c_void_p))).contents
    prototype = ctypes.WINFUNCTYPE(restype, c_void_p, *argtypes)
    return prototype(table[index])


def _release(pointer) -> None:
    try:
        _method(pointer, 2, c_ulonglong)(pointer)
    except Exception:
        pass


def _windows_volume(level_pct: int | None = None) -> int:
    ole32 = ctypes.OleDLL("ole32")
    ole32.CoInitializeEx(None, 2)
    enumerator = c_void_p()
    hr = ole32.CoCreateInstance(
        byref(CLSID_MMDEVICE_ENUMERATOR), None, CLSCTX_INPROC_SERVER, byref(IID_IMMDEVICE_ENUMERATOR), byref(enumerator)
    )
    if hr != 0:
        raise OSError(f"CoCreateInstance failed: 0x{hr & 0xFFFFFFFF:08x}")
    device = c_void_p()
    try:
        hr = _method(enumerator, 4, HRESULT, ctypes.c_int, ctypes.c_int, POINTER(c_void_p))(enumerator, 0, 0, byref(device))
        if hr != 0:
            raise OSError(f"GetDefaultAudioEndpoint failed: 0x{hr & 0xFFFFFFFF:08x}")
        endpoint = c_void_p()
        hr = _method(device, 3, HRESULT, POINTER(GUID), c_uint32, c_void_p, POINTER(c_void_p))(
            device, byref(IID_IAUDIOENDPOINTVOLUME), CLSCTX_INPROC_SERVER, None, byref(endpoint)
        )
        if hr != 0:
            raise OSError(f"Activate endpoint volume failed: 0x{hr & 0xFFFFFFFF:08x}")
        try:
            if level_pct is not None:
                hr = _method(endpoint, 7, HRESULT, c_float, c_void_p)(endpoint, level_pct / 100.0, None)
                if hr != 0:
                    raise OSError(f"SetMasterVolumeLevelScalar failed: 0x{hr & 0xFFFFFFFF:08x}")
            current = c_float()
            hr = _method(endpoint, 9, HRESULT, POINTER(c_float))(endpoint, byref(current))
            if hr != 0:
                raise OSError(f"GetMasterVolumeLevelScalar failed: 0x{hr & 0xFFFFFFFF:08x}")
            return int(round(current.value * 100))
        finally:
            _release(endpoint)
    finally:
        _release(device)
        _release(enumerator)

def _set_windows(level_pct: int) -> int:
    return _windows_volume(level_pct)

def _get_windows() -> int:
    return _windows_volume(None)


def run(arguments, context):
    device_id = arguments["device_id"]
    level_pct = int(arguments["level_pct"])
    fake = context.config.get("mode") == "fake"
    state_path = context.data_dir / "audio_state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)

    if fake:
        state_path.write_text(json.dumps({"device_id": device_id, "level_pct": level_pct}), encoding="utf-8")
        readback = json.loads(state_path.read_text(encoding="utf-8"))
        verified = readback["device_id"] == device_id and readback["level_pct"] == level_pct
        return {
            "status": "succeeded" if verified else "failed",
            "data": {"device_id": device_id, "level_pct": level_pct, "verified": verified},
            "verification": {"status": "verified" if verified else "failed", "method": "readback"},
        }

    if os.name != "nt":
        return {"status": "failed", "error": "tool_failed: windows audio endpoint unavailable", "data": {}}
    try:
        readback_level = _set_windows(level_pct)
    except Exception as exc:  # COM or device failure
        return {"status": "failed", "error": f"tool_failed: {exc}", "data": {}}
    verified = readback_level == level_pct
    return {
        "status": "succeeded" if verified else "failed",
        "data": {"device_id": device_id, "level_pct": level_pct, "verified": verified},
        "verification": {"status": "verified" if verified else "failed", "method": "readback"},
    }


def reconcile(arguments, context):
    """Reconcile a crashed dispatch by reading the current endpoint level."""

    if context.config.get("mode") == "fake":
        path = context.data_dir / "audio_state.json"
        if not path.exists():
            return {"status": "unknown"}
        state = json.loads(path.read_text(encoding="utf-8"))
        return {"status": "succeeded", "level_pct": state["level_pct"]}
    if os.name != "nt":
        return {"status": "unknown"}
    try:
        readback = _get_windows()
    except Exception:
        return {"status": "unknown"}
    return {"status": "succeeded", "level_pct": readback}
