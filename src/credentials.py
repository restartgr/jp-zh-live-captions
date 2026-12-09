"""Per-user Windows Credential Manager storage, scoped to this computer."""
import ctypes
from ctypes import wintypes as w
import json

class Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR),
        ("Comment", w.LPWSTR), ("LastWritten", w.FILETIME),
        ("CredentialBlobSize", w.DWORD), ("CredentialBlob", ctypes.c_void_p),
        ("Persist", w.DWORD), ("AttributeCount", w.DWORD),
        ("Attributes", ctypes.c_void_p), ("TargetAlias", w.LPWSTR), ("UserName", w.LPWSTR),
    ]

lib = ctypes.WinDLL("Advapi32", use_last_error=True)
ptr = ctypes.POINTER(Credential)
lib.CredReadW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.POINTER(ptr)]
lib.CredWriteW.argtypes = [ptr, w.DWORD]
lib.CredDeleteW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]
lib.CredFree.argtypes = [ctypes.c_void_p]
lib.CredFree.restype = None
NOT_FOUND = 1168

def load(provider):
    entry = ptr()
    if not lib.CredReadW("TeamsCC/Translation/" + provider, 1, 0, ctypes.byref(entry)):
        error = ctypes.get_last_error()
        if error == NOT_FOUND:
            return None
        raise ctypes.WinError(error)
    try:
        record = entry.contents
        return json.loads(ctypes.string_at(record.CredentialBlob, record.CredentialBlobSize))
    finally:
        lib.CredFree(entry)

def save(provider, key, region):
    target = "TeamsCC/Translation/" + provider
    if not key:
        if not lib.CredDeleteW(target, 1, 0):
            error = ctypes.get_last_error()
            if error != NOT_FOUND:
                raise ctypes.WinError(error)
        return
    raw = json.dumps({"key": key, "region": region}, ensure_ascii=False).encode()
    blob = ctypes.create_string_buffer(raw)
    entry = Credential(Type=1, TargetName=target, Persist=2, UserName=provider,
                       CredentialBlobSize=len(raw), CredentialBlob=ctypes.addressof(blob))
    if not lib.CredWriteW(ctypes.byref(entry), 0):
        raise ctypes.WinError(ctypes.get_last_error())
