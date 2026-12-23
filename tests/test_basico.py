import socket
import threading
from datetime import datetime

from mbprintcenter import snmp
from mbprintcenter.coletor import Coletor
from mbprintcenter.demo import FonteDemo
from mbprintcenter.spooler_events import parse_evento
from mbprintcenter.store import Store
from mbprintcenter.windows_printers import classificar_porta, descrever_status

XML_307 = """<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'>
<System><Provider Name='Microsoft-Windows-PrintService'/><EventID>307</EventID>
<TimeCreated SystemTime='2026-12-21T16:58:24.1234567Z'/><EventRecordID>4321</EventRecordID></System>
<UserData><DocumentPrinted xmlns='http://manifests.microsoft.com/win/2005/08/windows/printing/spooler/core/events'>
<Param1>12</Param1><Param2>Orçamento.pdf</Param2><Param3>caixa</Param3><Param4>\\\\PC-CAIXA</Param4>
<Param5>EPSON L3250 Series</Param5><Param6>USB001</Param6><Param7>123456</Param7><Param8>3</Param8>
</DocumentPrinted></UserData></Event>"""

XML_372 = """<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'>
<System><EventID>372</EventID><TimeCreated SystemTime='2026-12-21T17:00:00Z'/><EventRecordID>4322</EventRecordID></System>
<UserData><ChangePrinterDriverFailed xmlns='x'><Param1>Foto.jpg</Param1><Param2>caixa</Param2><Param3>Canon G3110 series</Param3></ChangePrinterDriverFailed></UserData></Event>"""


def test_evento_307():
    r = parse_evento(XML_307, ["EPSON L3250 Series"])
    assert r["record_id"] == 4321 and r["tipo"] == "impresso"
    assert r["impressora"] == "EPSON L3250 Series"
    assert r["paginas"] == 3 and r["bytes"] == 123456
    assert r["computador"] == "PC-CAIXA" and r["quando"] == "2026-12-21T16:58:24"


def test_evento_372_acha_impressora():
    r = parse_evento(XML_372, ["Canon G3110 series"])
    assert r["tipo"] == "erro" and r["impressora"] == "Canon G3110 series"


def test_portas():
    assert classificar_porta("USB001", "EPSON L3250")["conexao"] == "usb"
    assert classificar_porta("IP_192.168.0.25") == {"conexao": "rede", "ip": "192.168.0.25"}
    assert classificar_porta("WSD-abc")["conexao"] == "rede"
    assert classificar_porta("PORTPROMPT:", "Microsoft Print To PDF")["conexao"] == "virtual"
    assert descrever_status(0, 0x400)["offline"] is True
    assert descrever_status(0x10, 0)["erro"] is True


def _agente_falso(respostas):
    """Agente SNMP de teste: responde GET/GETNEXT a partir de um dicionário."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    oids = sorted(respostas, key=lambda o: [int(x) for x in o.split(".")])

    def resp_pdu(rid, oid, valor):
        if valor is None:
            v = bytes([0x82, 0])
        elif isinstance(valor, int):
            v = snmp._enc_int(valor)
        else:
            v = snmp._tlv(0x04, valor.encode())
        vb = snmp._tlv(0x30, snmp._enc_oid(oid) + v)
        pdu = snmp._tlv(0xA2, snmp._enc_int(rid) + snmp._enc_int(0) + snmp._enc_int(0) + snmp._tlv(0x30, vb))
        return snmp._tlv(0x30, snmp._enc_int(1) + snmp._tlv(0x04, b"public") + pdu)

    def loop():
        while True:
            try:
                data, addr = s.recvfrom(65535)
            except OSError:
                return
            _, msg, _ = snmp._read_tlv(data, 0)
            p = 0
            _, _, p = snmp._read_tlv(msg, p)
            _, _, p = snmp._read_tlv(msg, p)
            tipo, pdu, _ = snmp._read_tlv(msg, p)
            q = 0
            _, rid, q = snmp._read_tlv(pdu, q)
            _, _, q = snmp._read_tlv(pdu, q)
            _, _, q = snmp._read_tlv(pdu, q)
            _, vbl, _ = snmp._read_tlv(pdu, q)
            pos, out = 0, []
            while pos < len(vbl):
                _, vb, pos = snmp._read_tlv(vbl, pos)
                _, ob, _ = snmp._read_tlv(vb, 0)
                out.append(snmp._dec_oid(ob))
            rid = int.from_bytes(rid, "big", signed=True)
            if tipo == snmp.GET:
                # um varbind por pedido, para simplificar: concatena respostas
                vbs = b""
                for o in out:
                    val = respostas.get(o)
                    vbs += snmp._tlv(0x30, snmp._enc_oid(o) + (bytes([0x81, 0]) if val is None else (snmp._enc_int(val) if isinstance(val, int) else snmp._tlv(0x04, val.encode()))))
                pdu2 = snmp._tlv(0xA2, snmp._enc_int(rid) + snmp._enc_int(0) + snmp._enc_int(0) + snmp._tlv(0x30, vbs))
                s.sendto(snmp._tlv(0x30, snmp._enc_int(1) + snmp._tlv(0x04, b"public") + pdu2), addr)
            else:
                atual = [int(x) for x in out[0].split(".")]
                prox = next((o for o in oids if [int(x) for x in o.split(".")] > atual), None)
                s.sendto(resp_pdu(rid, prox or out[0], respostas.get(prox) if prox else None), addr)

    threading.Thread(target=loop, daemon=True).start()
    return s


def test_snmp_le_tintas():
    base = snmp.PRT_SUPPLIES
    dados = {
        snmp.HR_DEVICE_DESCR: "EPSON WF-C5710 Series",
        snmp.PRT_MARKER_LIFECOUNT: 48213,
        f"{base}.4.1.1": 3, f"{base}.4.1.2": 3, f"{base}.4.1.3": 4,
        f"{base}.6.1.1": "Black Ink", f"{base}.6.1.2": "Magenta Ink", f"{base}.6.1.3": "Waste Ink Box",
        f"{base}.8.1.1": 100, f"{base}.8.1.2": 200, f"{base}.8.1.3": 100,
        f"{base}.9.1.1": 64, f"{base}.9.1.2": 34, f"{base}.9.1.3": 10,
    }
    s = _agente_falso(dados)
    try:
        c = snmp.Client("127.0.0.1", port=s.getsockname()[1], timeout=1)
        tabela = c.walk(base)
        assert tabela[f"{base}.9.1.2"] == 34 and len(tabela) == 12
        info = snmp.ler_impressora("127.0.0.1", porta=s.getsockname()[1], timeout=1)
        assert info["descricao"] == "EPSON WF-C5710 Series"
        assert info["contador_paginas"] == 48213
        tintas = {t["cor"]: t["percentual"] for t in info["suprimentos"] if t["tipo"] == "tinta"}
        assert tintas == {"K": 64, "M": 17}
        assert [t["tipo"] for t in info["suprimentos"]].count("descarte") == 1
    finally:
        s.close()


def test_coletor_demo(tmp_path):
    store = Store(tmp_path / "t.db")
    c = Coletor(store, FonteDemo())
    c.ler_uma_vez(forcar_rede=True)
    e = c.estado()
    assert e["resumo"]["total"] == 6
    assert any(a["nivel"] == "recarga" for a in e["alertas"])
    wf = next(p for p in e["impressoras"] if p["nome"].startswith("EPSON WF"))
    assert {t["cor"] for t in wf["tintas"]} == {"K", "C", "M", "Y"}
    # segunda leitura não duplica eventos
    antes = store.ultimo_record_id()
    c.ler_uma_vez()
    assert store.ultimo_record_id() == antes


def test_config(tmp_path):
    store = Store(tmp_path / "t.db")
    store.salvar_config("X", {"apelido": "Balcão", "alerta_min": "150", "tipo_tinta": "Pigmentada"})
    cfg = store.configs()["X"]
    assert cfg["alerta_min"] == 100 and cfg["apelido"] == "Balcão"


def test_cores():
    assert snmp.cor_do_suprimento("Photo Black Ink") == "PB"
    assert snmp.cor_do_suprimento("Cyan Toner") == "C"
    assert snmp.cor_do_suprimento("PGBK") == "K"
