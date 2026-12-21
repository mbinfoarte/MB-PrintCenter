"""Leitura do registro de impressões do Windows (log PrintService/Operational).

Eventos usados:
  307  documento impresso (impressora, páginas, usuário, computador)
  310  documento excluído/cancelado
  372  falha ao imprimir o documento
"""

from __future__ import annotations

import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

IS_WINDOWS = sys.platform == "win32"
CANAL = "Microsoft-Windows-PrintService/Operational"
EVENTOS = {307: "impresso", 310: "cancelado", 372: "erro"}

if IS_WINDOWS:  # pragma: no cover
    import win32api
    import win32evtlog


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _hora_utc(texto: str) -> str:
    """'2026-12-21T16:58:24.1234567Z' -> '2026-12-21T16:58:24' (UTC)."""
    t = texto.strip().rstrip("Z")
    if "." in t:
        t = t.split(".", 1)[0]
    try:
        return datetime.fromisoformat(t).replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return t[:19]


def _int(v: str | None) -> int:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return 0


def parse_evento(xml: str, impressoras_conhecidas: list[str] | None = None) -> dict | None:
    """Converte o XML de um evento em registro. Devolve None se não for de interesse."""
    root = ET.fromstring(xml)
    eid = rid = None
    quando = ""
    params: list[tuple[int, str]] = []
    for el in root.iter():
        nome = _local(el.tag)
        if nome == "EventID" and eid is None:
            eid = _int(el.text)
        elif nome == "EventRecordID":
            rid = _int(el.text)
        elif nome == "TimeCreated":
            quando = _hora_utc(el.get("SystemTime", ""))
        elif nome.startswith("Param") and nome[5:].isdigit():
            params.append((int(nome[5:]), (el.text or "").strip()))
    if eid not in EVENTOS or rid is None:
        return None
    params.sort()
    p = {i: v for i, v in params}

    # Descobre a impressora: primeiro procura um parâmetro igual a uma impressora conhecida.
    impressora = ""
    conhecidas = {n.lower(): n for n in (impressoras_conhecidas or [])}
    for _i, v in params:
        if v.lower() in conhecidas:
            impressora = conhecidas[v.lower()]
            break
    if not impressora:
        impressora = {307: p.get(5, ""), 310: p.get(4, ""), 372: p.get(3, "")}[eid]

    reg = {
        "record_id": rid,
        "evento": eid,
        "tipo": EVENTOS[eid],
        "quando": quando,
        "impressora": impressora,
        "documento": "",
        "usuario": "",
        "computador": "",
        "paginas": 0,
        "bytes": 0,
    }
    if eid == 307:
        reg.update(
            documento=p.get(2, ""),
            usuario=p.get(3, ""),
            computador=p.get(4, "").lstrip("\\"),
            bytes=_int(p.get(7)),
            paginas=_int(p.get(8)),
        )
    elif eid == 310:
        reg.update(documento=p.get(2, ""), usuario=p.get(3, ""))
    elif eid == 372:
        reg.update(documento=p.get(1, ""), usuario=p.get(2, ""), paginas=_int(p.get(6)))
    return reg


def ler_eventos(depois_de: int = 0, impressoras_conhecidas: list[str] | None = None, limite: int = 20000) -> list[dict]:
    """Lê os eventos novos (EventRecordID > depois_de), do mais antigo ao mais novo."""
    if not IS_WINDOWS:
        return []
    ids = " or ".join(f"EventID={i}" for i in EVENTOS)  # pragma: no cover
    consulta = f"*[System[({ids}) and EventRecordID > {int(depois_de)}]]"  # pragma: no cover
    try:  # pragma: no cover
        h = win32evtlog.EvtQuery(CANAL, win32evtlog.EvtQueryChannelPath | win32evtlog.EvtQueryForwardDirection, consulta)
    except Exception:  # pragma: no cover - log inexistente ou sem permissão
        return []
    out: list[dict] = []  # pragma: no cover
    while len(out) < limite:  # pragma: no cover
        try:
            lote = win32evtlog.EvtNext(h, 200)
        except Exception:
            break
        if not lote:
            break
        for ev in lote:
            try:
                xml = win32evtlog.EvtRender(ev, win32evtlog.EvtRenderEventXml)
                reg = parse_evento(xml, impressoras_conhecidas)
            except Exception:
                continue
            if reg:
                out.append(reg)
    return out  # pragma: no cover


def log_ativo() -> bool | None:
    """True/False se o registro de impressões está ligado; None se não deu para saber."""
    if not IS_WINDOWS:
        return None
    try:  # pragma: no cover
        r = subprocess.run(
            ["wevtutil", "gl", CANAL],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        for linha in r.stdout.splitlines():
            if linha.strip().lower().startswith("enabled:"):
                return linha.split(":", 1)[1].strip().lower() == "true"
    except Exception:  # pragma: no cover
        return None
    return None  # pragma: no cover


def ativar_log() -> None:
    """Liga o registro (50 MB) pedindo permissão de administrador ao Windows."""
    if not IS_WINDOWS:
        raise RuntimeError("Disponível só no Windows")
    win32api.ShellExecute(  # pragma: no cover
        0, "runas", "wevtutil.exe", f'sl "{CANAL}" /e:true /ms:52428800', None, 0
    )
