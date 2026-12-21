"""Dispositivos de impressão ligados na USB agora (como o Painel de Controle vê).

Usa a interface USBPRINT do Windows:
  * quais impressoras USB estão presentes (cabo ligado e impressora acesa);
  * qual porta do spooler (USB001, USB002...) cada uma usa;
  * o IEEE 1284 Device ID (fabricante e modelo que a própria impressora informa).
Tudo aqui é só leitura.
"""

from __future__ import annotations

import re
import sys

IS_WINDOWS = sys.platform == "win32"
GUID_USBPRINT = "{28d78fad-5a12-11d1-ae5b-0000f803a8c2}"
IOCTL_USBPRINT_GET_1284_ID = 0x220034

VENDORS = {0x04B8: "EPSON", 0x04A9: "Canon", 0x132B: "KONICA MINOLTA", 0x03F0: "HP", 0x04F9: "Brother", 0x0482: "Kyocera", 0x043D: "Lexmark", 0x04E8: "Samsung", 0x0924: "Xerox", 0x05CA: "Ricoh"}

_VIDPID = re.compile(r"vid_([0-9a-f]{4})&pid_([0-9a-f]{4})", re.I)


def parse_1284(texto: str) -> dict:
    """'MFG:EPSON;CMD:...;MDL:L3250 Series;...' -> {'MFG': 'EPSON', 'MDL': 'L3250 Series', ...}"""
    out = {}
    for parte in texto.split(";"):
        if ":" in parte:
            k, v = parte.split(":", 1)
            k = k.strip().upper()
            alias = {"MANUFACTURER": "MFG", "MODEL": "MDL", "COMMAND SET": "CMD", "DESCRIPTION": "DES", "CLASS": "CLS"}
            out[alias.get(k, k)] = v.strip()
    return out


def chave_registro(caminho: str) -> str:
    r"""'\\?\usb#vid_...#{guid}' -> nome da subchave em DeviceClasses ('##?#usb#vid_...#{guid}')."""
    return "##?#" + caminho[4:] if caminho.startswith("\\\\?\\") else caminho


def vid_pid(caminho: str) -> tuple[int | None, int | None]:
    m = _VIDPID.search(caminho or "")
    if not m:
        return None, None
    return int(m.group(1), 16), int(m.group(2), 16)


def raiz_dispositivo(caminho: str) -> str:
    """Identifica o aparelho físico (sem o número da interface MI_xx), para agrupar interfaces."""
    c = (caminho or "").lower()
    c = re.sub(r"&mi_\d\d", "", c)
    return c.split("#{", 1)[0]


# ------------------------------------------------------------------- Windows

if IS_WINDOWS:  # pragma: no cover
    import ctypes
    import ctypes.wintypes as wt
    import winreg

    class _GUID(ctypes.Structure):
        _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD), ("Data4", ctypes.c_ubyte * 8)]

    class _SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("InterfaceClassGuid", _GUID), ("Flags", wt.DWORD), ("Reserved", ctypes.c_void_p)]

    def _guid(texto: str) -> _GUID:
        g = _GUID()
        ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(texto), ctypes.byref(g))
        return g

    _setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    _setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(_GUID), wt.LPCWSTR, wt.HWND, wt.DWORD]
    _setupapi.SetupDiEnumDeviceInterfaces.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(_GUID), wt.DWORD, ctypes.POINTER(_SP_DEVICE_INTERFACE_DATA)]
    _setupapi.SetupDiEnumDeviceInterfaces.restype = wt.BOOL
    _setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_SP_DEVICE_INTERFACE_DATA), ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.c_void_p]
    _setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wt.BOOL
    _setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    _kernel32.CreateFileW.restype = ctypes.c_void_p
    _kernel32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, ctypes.c_void_p]
    _kernel32.DeviceIoControl.argtypes = [ctypes.c_void_p, wt.DWORD, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.c_void_p]
    _kernel32.DeviceIoControl.restype = wt.BOOL
    _kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    _INVALID = ctypes.c_void_p(-1).value

    def _caminhos_presentes() -> list[str]:
        g = _guid(GUID_USBPRINT)
        hdev = _setupapi.SetupDiGetClassDevsW(ctypes.byref(g), None, None, 0x02 | 0x10)  # PRESENT | DEVICEINTERFACE
        if not hdev or hdev == _INVALID:
            raise OSError(ctypes.get_last_error(), "SetupDiGetClassDevs")
        out = []
        try:
            i = 0
            while True:
                ifd = _SP_DEVICE_INTERFACE_DATA()
                ifd.cbSize = ctypes.sizeof(_SP_DEVICE_INTERFACE_DATA)
                if not _setupapi.SetupDiEnumDeviceInterfaces(hdev, None, ctypes.byref(g), i, ctypes.byref(ifd)):
                    break
                i += 1
                req = wt.DWORD(0)
                _setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(ifd), None, 0, ctypes.byref(req), None)
                if not req.value:
                    continue
                buf = ctypes.create_string_buffer(req.value)
                ctypes.cast(buf, ctypes.POINTER(wt.DWORD))[0] = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
                if _setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(ifd), buf, req.value, None, None):
                    out.append(ctypes.wstring_at(ctypes.addressof(buf) + 4))
        finally:
            _setupapi.SetupDiDestroyDeviceInfoList(hdev)
        return out

    def _porta_do_caminho(caminho: str) -> str | None:
        base = r"SYSTEM\CurrentControlSet\Control\DeviceClasses" + "\\" + GUID_USBPRINT
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + "\\" + chave_registro(caminho) + r"\#\Device Parameters") as k:
                numero, _ = winreg.QueryValueEx(k, "Port Number")
                try:
                    nome, _ = winreg.QueryValueEx(k, "Base Name")
                except OSError:
                    nome = "USB"
                return f"{nome}{int(numero):03d}"
        except OSError:
            return None

    def _id_1284(caminho: str) -> str:
        h = _kernel32.CreateFileW(caminho, 0x80000000, 0x1 | 0x2, None, 3, 0, None)  # GENERIC_READ, share rw, OPEN_EXISTING
        if not h or h == _INVALID:
            return ""
        try:
            buf = ctypes.create_string_buffer(1024)
            n = wt.DWORD(0)
            if not _kernel32.DeviceIoControl(h, IOCTL_USBPRINT_GET_1284_ID, None, 0, buf, 1024, ctypes.byref(n), None):
                return ""
            dados = buf.raw[: n.value]
            if len(dados) > 2:
                dados = dados[2:]
            return dados.split(b"\x00", 1)[0].decode("latin-1", "replace")
        finally:
            _kernel32.CloseHandle(h)


def listar_usb(ler_id: bool = True) -> list[dict]:
    """Impressoras USB presentes agora. Lança OSError se o Windows não responder."""
    if not IS_WINDOWS:
        return []
    out = []  # pragma: no cover
    for caminho in _caminhos_presentes():  # pragma: no cover
        vid, pid = vid_pid(caminho)
        ident = parse_1284(_id_1284(caminho)) if ler_id else {}
        fabricante = ident.get("MFG") or VENDORS.get(vid or -1, "")
        out.append(
            {
                "caminho": caminho,
                "porta": _porta_do_caminho(caminho),
                "vid": vid,
                "pid": pid,
                "fabricante": fabricante,
                "modelo": ident.get("MDL") or "",
                "descricao": ident.get("DES") or "",
                "raiz": raiz_dispositivo(caminho),
            }
        )
    return out  # pragma: no cover


def link_driver(fabricante: str, modelo: str) -> dict:
    """Página oficial de drivers do fabricante (o download e a instalação ficam com a pessoa)."""
    f = (fabricante or "").lower()
    if "epson" in f:
        return {"site": "Epson Brasil", "url": "https://epson.com.br/Suporte/Impressoras/sh/s1"}
    if "canon" in f:
        return {"site": "Canon Brasil", "url": "https://www.canon.com.br/suporte"}
    return {"site": "", "url": ""}
