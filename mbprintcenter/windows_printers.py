"""Leitura das impressoras instaladas no Windows (spooler).

Tudo aqui é só leitura, exceto `imprimir_pagina_teste`, que pede ao próprio
Windows a página de teste padrão da impressora.
"""

from __future__ import annotations

import ipaddress
import re
import subprocess
import sys

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:  # pragma: no cover - só existe no Windows
    import winreg

    import win32print

# Atributos e status do spooler (winspool.h)
ATTR_WORK_OFFLINE = 0x00000400
ATTR_NETWORK = 0x00000010
ATTR_SHARED = 0x00000008

STATUS = {
    0x00000001: "Pausada",
    0x00000002: "Erro",
    0x00000004: "Excluindo trabalho",
    0x00000008: "Papel atolado",
    0x00000010: "Sem papel",
    0x00000020: "Alimentação manual",
    0x00000040: "Problema no papel",
    0x00000080: "Offline",
    0x00000100: "Ocupada",
    0x00000200: "Imprimindo",
    0x00000400: "Bandeja de saída cheia",
    0x00001000: "Indisponível",
    0x00002000: "Aguardando",
    0x00004000: "Processando",
    0x00008000: "Inicializando",
    0x00010000: "Aquecendo",
    0x00020000: "Tinta/toner baixo",
    0x00040000: "Sem tinta/toner",
    0x00080000: "Página muito complexa",
    0x00100000: "Precisa de atenção",
    0x00200000: "Sem memória",
    0x00400000: "Tampa aberta",
    0x00800000: "Status desconhecido",
    0x01000000: "Economia de energia",
}
STATUS_ERRO = 0x00000002 | 0x00000008 | 0x00000010 | 0x00000040 | 0x00040000 | 0x00100000 | 0x00400000 | 0x00200000
STATUS_OFFLINE = 0x00000080 | 0x00001000

JOB_STATUS = {
    0x0001: "Pausado",
    0x0002: "Erro",
    0x0004: "Excluindo",
    0x0008: "Enviando",
    0x0010: "Imprimindo",
    0x0020: "Impressora offline",
    0x0040: "Sem papel",
    0x0080: "Impresso",
    0x0100: "Excluído",
    0x0200: "Bloqueado pelo driver",
    0x0400: "Precisa de atenção",
    0x0800: "Reiniciando",
    0x1000: "Concluído",
}
JOB_ERRO = 0x0002 | 0x0020 | 0x0040 | 0x0200 | 0x0400

_VIRTUAIS_PORTA = ("PORTPROMPT:", "NUL:", "FILE:", "SHRFAX:", "XPSPORT:", "ONENOTE", "NE00:")
_VIRTUAIS_DRIVER = ("microsoft print to pdf", "microsoft xps", "onenote", "fax", "pdf", "send to")

_IP_RE = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3})")


def classificar_porta(porta: str, driver: str = "", nome: str = "") -> dict:
    """Diz se a impressora é USB, rede, compartilhada ou virtual, e o IP se der."""
    p = (porta or "").strip()
    pu = p.upper()
    d = (driver or "").lower()
    if pu.startswith(_VIRTUAIS_PORTA) or any(v in d for v in _VIRTUAIS_DRIVER) or any(
        v in (nome or "").lower() for v in ("pdf", "xps", "onenote", "fax")
    ):
        return {"conexao": "virtual", "ip": None}
    if nome.startswith("\\\\") or p.startswith("\\\\"):
        return {"conexao": "compartilhada", "ip": None}
    if pu.startswith(("USB", "DOT4")):
        return {"conexao": "usb", "ip": None}
    if pu.startswith(("LPT", "COM")):
        return {"conexao": "local", "ip": None}
    if pu.startswith("WSD"):
        return {"conexao": "rede", "ip": None}
    m = _IP_RE.search(p)
    if m:
        try:
            ipaddress.IPv4Address(m.group(1))
            return {"conexao": "rede", "ip": m.group(1)}
        except ValueError:
            pass
    # Porta TCP/IP com nome de host, ou porta de fabricante (EpsonNet, Canon BJNP etc.)
    return {"conexao": "rede", "ip": None}


def descrever_status(status: int, atributos: int) -> dict:
    textos = [t for bit, t in STATUS.items() if status & bit]
    offline = bool(atributos & ATTR_WORK_OFFLINE) or bool(status & STATUS_OFFLINE)
    erro = bool(status & STATUS_ERRO)
    if offline and "Offline" not in textos:
        textos.insert(0, "Offline")
    return {"offline": offline, "erro": erro, "textos": textos or ["Pronta"]}


def _ip_da_porta_tcp(porta: str) -> str | None:  # pragma: no cover - Windows
    """Procura no registro o IP/host de uma porta TCP/IP padrão."""
    chaves = [
        r"SYSTEM\CurrentControlSet\Control\Print\Monitors\Standard TCP/IP Port\Ports",
    ]
    for base in chaves:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + "\\" + porta) as k:
                for valor in ("IPAddress", "HostName"):
                    try:
                        v, _ = winreg.QueryValueEx(k, valor)
                        if v:
                            return str(v)
                    except OSError:
                        continue
        except OSError:
            continue
    return None


def _ip_da_porta_wsd(porta: str) -> str | None:  # pragma: no cover - Windows
    """Portas WSD guardam o endereço do dispositivo em SWD\\PRINTENUM; tenta achar um IP."""
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\Print\Monitors\WSD Port\Ports" + "\\" + porta,
        ) as k:
            i = 0
            while True:
                try:
                    _nome, valor, _t = winreg.EnumValue(k, i)
                except OSError:
                    break
                m = _IP_RE.search(str(valor))
                if m:
                    return m.group(1)
                i += 1
    except OSError:
        pass
    return None


def listar_impressoras(incluir_virtuais: bool = False) -> list[dict]:
    if not IS_WINDOWS:
        return []
    flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS  # pragma: no cover
    out = []  # pragma: no cover
    for p in win32print.EnumPrinters(flags, None, 2):  # pragma: no cover
        nome = p.get("pPrinterName") or ""
        porta = p.get("pPortName") or ""
        driver = p.get("pDriverName") or ""
        cls = classificar_porta(porta, driver, nome)
        if cls["conexao"] == "virtual" and not incluir_virtuais:
            continue
        if cls["conexao"] == "rede" and not cls["ip"]:
            cls["ip"] = _ip_da_porta_tcp(porta) or (_ip_da_porta_wsd(porta) if porta.upper().startswith("WSD") else None)
        st = descrever_status(int(p.get("Status") or 0), int(p.get("Attributes") or 0))
        out.append(
            {
                "nome": nome,
                "porta": porta,
                "driver": driver,
                "local": p.get("pLocation") or "",
                "comentario": p.get("pComment") or "",
                "trabalhos_na_fila": int(p.get("cJobs") or 0),
                **cls,
                **st,
            }
        )
    out.sort(key=lambda x: x["nome"].lower())  # pragma: no cover
    return out  # pragma: no cover


def fila(nome_impressora: str) -> list[dict]:
    """Trabalhos que estão agora na fila da impressora."""
    if not IS_WINDOWS:
        return []
    out = []  # pragma: no cover
    try:  # pragma: no cover
        h = win32print.OpenPrinter(nome_impressora)
    except Exception:  # pragma: no cover
        return []
    try:  # pragma: no cover
        for j in win32print.EnumJobs(h, 0, 50, 1):
            st = int(j.get("Status") or 0)
            textos = [t for bit, t in JOB_STATUS.items() if st & bit]
            if j.get("pStatus"):
                textos.insert(0, j["pStatus"])
            out.append(
                {
                    "id": j.get("JobId"),
                    "documento": j.get("pDocument") or "",
                    "usuario": j.get("pUserName") or "",
                    "paginas": j.get("TotalPages") or 0,
                    "status": ", ".join(textos) or "Na fila",
                    "erro": bool(st & JOB_ERRO),
                }
            )
    finally:  # pragma: no cover
        win32print.ClosePrinter(h)
    return out  # pragma: no cover


def imprimir_pagina_teste(nome_impressora: str) -> None:
    """Pede ao Windows a página de teste padrão (a mesma do botão nas Propriedades)."""
    if not IS_WINDOWS:
        raise RuntimeError("Disponível só no Windows")
    subprocess.Popen(  # pragma: no cover
        ["rundll32.exe", "printui.dll,PrintUIEntry", "/k", "/n", nome_impressora],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
