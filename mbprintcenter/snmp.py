"""Cliente SNMP v2c mínimo (só leitura), sem dependências externas.

Usado para ler das impressoras de rede: nível de tinta/toner (Printer-MIB,
RFC 3805), contador total de páginas e descrição do equipamento.
"""

from __future__ import annotations

import random
import socket
from dataclasses import dataclass

# Tipos BER
_INTEGER = 0x02
_OCTET_STRING = 0x04
_NULL = 0x05
_OID = 0x06
_SEQUENCE = 0x30
_IPADDRESS = 0x40
_COUNTER32 = 0x41
_GAUGE32 = 0x42
_TIMETICKS = 0x43
_COUNTER64 = 0x46
_NO_SUCH_OBJECT = 0x80
_NO_SUCH_INSTANCE = 0x81
_END_OF_MIB = 0x82

GET = 0xA0
GETNEXT = 0xA1
RESPONSE = 0xA2

# OIDs úteis
SYS_DESCR = "1.3.6.1.2.1.1.1.0"
HR_DEVICE_DESCR = "1.3.6.1.2.1.25.3.2.1.3.1"
HR_PRINTER_STATUS = "1.3.6.1.2.1.25.3.5.1.1.1"
PRT_MARKER_LIFECOUNT = "1.3.6.1.2.1.43.10.2.1.4.1.1"
PRT_SUPPLIES = "1.3.6.1.2.1.43.11.1.1"  # tabela de suprimentos
PRT_SUPPLY_DESCR = PRT_SUPPLIES + ".6"
PRT_SUPPLY_MAX = PRT_SUPPLIES + ".8"
PRT_SUPPLY_LEVEL = PRT_SUPPLIES + ".9"
PRT_SUPPLY_CLASS = PRT_SUPPLIES + ".4"  # 3 = consumido (tinta), 4 = recebe (descarte)
PRT_SUPPLY_TYPE = PRT_SUPPLIES + ".5"  # 3 toner, 4 waste toner, 5 ink, 6 ink cartridge, 8 waste ink...


class SnmpError(Exception):
    pass


# ---------------------------------------------------------------- codificação


def _enc_len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    out = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(out)]) + out


def _tlv(tag: int, value: bytes) -> bytes:
    return bytes([tag]) + _enc_len(len(value)) + value


def _enc_int(n: int) -> bytes:
    length = max(1, (n.bit_length() + 8) // 8)
    return _tlv(_INTEGER, n.to_bytes(length, "big", signed=True))


def _enc_oid(oid: str) -> bytes:
    parts = [int(p) for p in oid.strip(".").split(".")]
    if len(parts) < 2:
        raise ValueError(f"OID inválido: {oid}")
    body = bytearray([parts[0] * 40 + parts[1]])
    for p in parts[2:]:
        chunk = [p & 0x7F]
        p >>= 7
        while p:
            chunk.append(0x80 | (p & 0x7F))
            p >>= 7
        body.extend(reversed(chunk))
    return _tlv(_OID, bytes(body))


def encode_request(pdu_type: int, request_id: int, oids: list[str], community: str = "public") -> bytes:
    varbinds = b"".join(_tlv(_SEQUENCE, _enc_oid(o) + _tlv(_NULL, b"")) for o in oids)
    pdu = _tlv(
        pdu_type,
        _enc_int(request_id) + _enc_int(0) + _enc_int(0) + _tlv(_SEQUENCE, varbinds),
    )
    return _tlv(_SEQUENCE, _enc_int(1) + _tlv(_OCTET_STRING, community.encode()) + pdu)


# -------------------------------------------------------------- decodificação


def _read_tlv(data: bytes, pos: int) -> tuple[int, bytes, int]:
    if pos + 2 > len(data):
        raise SnmpError("resposta SNMP truncada")
    tag = data[pos]
    length = data[pos + 1]
    pos += 2
    if length & 0x80:
        nbytes = length & 0x7F
        length = int.from_bytes(data[pos : pos + nbytes], "big")
        pos += nbytes
    end = pos + length
    if end > len(data):
        raise SnmpError("resposta SNMP truncada")
    return tag, data[pos:end], end


def _dec_oid(body: bytes) -> str:
    if not body:
        return ""
    first = body[0]
    parts = [first // 40, first % 40] if first < 80 else [2, first - 80]
    val = 0
    for b in body[1:]:
        val = (val << 7) | (b & 0x7F)
        if not b & 0x80:
            parts.append(val)
            val = 0
    return ".".join(str(p) for p in parts)


def _dec_value(tag: int, body: bytes):
    if tag == _INTEGER:
        return int.from_bytes(body, "big", signed=True) if body else 0
    if tag in (_COUNTER32, _GAUGE32, _TIMETICKS, _COUNTER64):
        return int.from_bytes(body, "big", signed=False) if body else 0
    if tag == _OCTET_STRING:
        return body
    if tag == _OID:
        return _dec_oid(body)
    if tag == _IPADDRESS:
        return ".".join(str(b) for b in body)
    if tag in (_NULL, _NO_SUCH_OBJECT, _NO_SUCH_INSTANCE, _END_OF_MIB):
        return None
    return body


@dataclass
class Response:
    request_id: int
    error_status: int
    varbinds: list[tuple[str, int, object]]  # (oid, tag, valor)


def decode_response(data: bytes) -> Response:
    tag, msg, _ = _read_tlv(data, 0)
    if tag != _SEQUENCE:
        raise SnmpError("mensagem SNMP inválida")
    pos = 0
    _, _version, pos = _read_tlv(msg, pos)
    _, _community, pos = _read_tlv(msg, pos)
    pdu_tag, pdu, _ = _read_tlv(msg, pos)
    if pdu_tag != RESPONSE:
        raise SnmpError(f"PDU inesperada: {pdu_tag:#x}")
    p = 0
    _, rid, p = _read_tlv(pdu, p)
    _, err, p = _read_tlv(pdu, p)
    _, _idx, p = _read_tlv(pdu, p)
    _, vbl, p = _read_tlv(pdu, p)
    varbinds = []
    q = 0
    while q < len(vbl):
        _, vb, q = _read_tlv(vbl, q)
        _, oid_body, r = _read_tlv(vb, 0)
        vtag, vbody, _ = _read_tlv(vb, r)
        varbinds.append((_dec_oid(oid_body), vtag, _dec_value(vtag, vbody)))
    return Response(
        int.from_bytes(rid, "big", signed=True),
        int.from_bytes(err, "big", signed=True),
        varbinds,
    )


# ---------------------------------------------------------------- transporte


class Client:
    def __init__(self, host: str, community: str = "public", port: int = 161, timeout: float = 1.5, retries: int = 1):
        self.host = host
        self.community = community
        self.port = port
        self.timeout = timeout
        self.retries = retries

    def _request(self, pdu_type: int, oids: list[str]) -> Response:
        rid = random.randint(1, 0x7FFFFFFF)
        packet = encode_request(pdu_type, rid, oids, self.community)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(self.timeout)
            for _ in range(self.retries + 1):
                s.sendto(packet, (self.host, self.port))
                try:
                    while True:
                        data, _addr = s.recvfrom(65535)
                        resp = decode_response(data)
                        if resp.request_id == rid:
                            return resp
                except socket.timeout:
                    continue
        raise SnmpError(f"sem resposta SNMP de {self.host}")

    def get(self, oids: list[str]) -> dict[str, object]:
        resp = self._request(GET, oids)
        return {oid: val for oid, tag, val in resp.varbinds if tag not in (_NO_SUCH_OBJECT, _NO_SUCH_INSTANCE, _END_OF_MIB)}

    def walk(self, base: str, limit: int = 500) -> dict[str, object]:
        out: dict[str, object] = {}
        current = base
        prefix = base.strip(".") + "."
        for _ in range(limit):
            resp = self._request(GETNEXT, [current])
            if resp.error_status or not resp.varbinds:
                break
            oid, tag, val = resp.varbinds[0]
            if tag == _END_OF_MIB or not oid.startswith(prefix) or oid == current:
                break
            out[oid] = val
            current = oid
        return out


# ------------------------------------------------------------- alto nível

_CORES = [
    ("photo black", "PB"), ("foto preto", "PB"), ("matte black", "MK"), ("preto fosco", "MK"),
    ("light cyan", "LC"), ("light magenta", "LM"),
    ("black", "K"), ("preto", "K"), ("pgbk", "K"), ("bk", "K"),
    ("cyan", "C"), ("ciano", "C"),
    ("magenta", "M"),
    ("yellow", "Y"), ("amarelo", "Y"),
    ("gray", "GY"), ("grey", "GY"), ("cinza", "GY"), ("red", "R"), ("vermelho", "R"),
]


def cor_do_suprimento(descricao: str) -> str:
    d = descricao.lower()
    for chave, cor in _CORES:
        if chave in d:
            return cor
    return "?"


def _texto(v) -> str:
    if isinstance(v, bytes):
        return v.decode("utf-8", "replace").strip("\x00 ").strip()
    return "" if v is None else str(v)


def ler_impressora(host: str, community: str = "public", timeout: float = 1.5, porta: int = 161) -> dict:
    """Lê modelo, contador e suprimentos. Lança SnmpError se não responder."""
    c = Client(host, community, port=porta, timeout=timeout)
    base = c.get([SYS_DESCR, HR_DEVICE_DESCR, PRT_MARKER_LIFECOUNT, HR_PRINTER_STATUS])
    info: dict = {
        "descricao": _texto(base.get(HR_DEVICE_DESCR) or base.get(SYS_DESCR)),
        "contador_paginas": base.get(PRT_MARKER_LIFECOUNT) if isinstance(base.get(PRT_MARKER_LIFECOUNT), int) else None,
        "status_snmp": base.get(HR_PRINTER_STATUS),
        "suprimentos": [],
    }
    try:
        tabela = c.walk(PRT_SUPPLIES)
    except SnmpError:
        tabela = {}

    def col(n: int) -> dict[str, object]:
        p = f"{PRT_SUPPLIES}.{n}."
        return {k[len(p):]: v for k, v in tabela.items() if k.startswith(p)}

    descr, maxc, nivel, classe = col(6), col(8), col(9), col(4)
    for idx, d in descr.items():
        texto = _texto(d)
        mx = maxc.get(idx)
        lv = nivel.get(idx)
        if classe.get(idx) == 4:  # recipiente de descarte
            tipo = "descarte"
        else:
            tipo = "tinta"
        pct = None
        if isinstance(mx, int) and isinstance(lv, int) and mx > 0 and lv >= 0:
            pct = max(0, min(100, round(lv * 100 / mx)))
        elif lv == -3:  # "ainda tem", sem medir
            pct = None
        info["suprimentos"].append(
            {"descricao": texto, "cor": cor_do_suprimento(texto), "percentual": pct, "tipo": tipo}
        )
    return info
