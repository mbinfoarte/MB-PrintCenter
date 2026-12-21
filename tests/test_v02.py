import sqlite3
import struct

from mbprintcenter import tinta_usb, usb_devices
from mbprintcenter.coletor import Coletor
from mbprintcenter.demo import FonteDemo, configurar_demo
from mbprintcenter.store import Store


def _st2(elementos):
    corpo = b"".join(bytes([t, len(v)]) + v for t, v in elementos)
    return b"\x00@BDC ST2\r\n" + struct.pack("<H", len(corpo)) + corpo


def test_parse_st2_tintas():
    tinta = bytes([3, 0x01, 0x00, 58, 0x03, 0x01, 70, 0x04, 0x02, 15, 0x05, 0x03, 44])
    r = tinta_usb.parse_st2(_st2([(0x01, b"\x04"), (0x0F, tinta)]))
    assert r["erro"] is None and r["status"] == "Pronta"
    assert [(t["cor"], t["percentual"]) for t in r["tintas"]] == [("K", 58), ("C", 70), ("M", 15), ("Y", 44)]


def test_parse_st2_lixo():
    assert tinta_usb.parse_st2(b"")["erro"]
    assert tinta_usb.parse_st2(b"qualquer coisa")["erro"]


def test_ler_status_pelo_transporte_mock():
    from epson_usb import open_mock

    r = tinta_usb.ler_status_epson("", transporte=open_mock())
    assert r["erro"] is None and r["status"] == "Pronta" and r["tintas"] == []


def test_candidatos_mi():
    c = tinta_usb.caminhos_candidatos(r"\\?\usb#vid_04b8&pid_1186&mi_00#7&1#{28d78fad-5a12-11d1-ae5b-0000f803a8c2}")
    assert len(c) == 3 and "mi_01" in c[1]


def test_usb_helpers():
    assert usb_devices.parse_1284("MFG:EPSON;CMD:ESCPL2;MDL:L3250 Series;CLS:PRINTER;")["MDL"] == "L3250 Series"
    p = r"\\?\usb#vid_04b8&pid_1186&mi_00#7&abc&0&0000#{28d78fad-5a12-11d1-ae5b-0000f803a8c2}"
    assert usb_devices.vid_pid(p) == (0x04B8, 0x1186)
    assert usb_devices.chave_registro(p).startswith("##?#usb#vid_04b8")
    assert usb_devices.raiz_dispositivo(p) == usb_devices.raiz_dispositivo(p.replace("mi_00", "mi_01"))
    assert "epson" in usb_devices.link_driver("EPSON", "L3250")["url"]


def test_migracao_banco_v01(tmp_path):
    db = tmp_path / "v01.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE config_impressora (impressora TEXT PRIMARY KEY, apelido TEXT DEFAULT '', tipo_tinta TEXT DEFAULT '', alerta_min INTEGER DEFAULT 20, ip TEXT DEFAULT '', comunidade TEXT DEFAULT 'public')")
    con.execute("INSERT INTO config_impressora(impressora, apelido) VALUES('X', 'Velha')")
    con.commit()
    con.close()
    s = Store(db)
    c = s.configs()["X"]
    assert c["apelido"] == "Velha" and c["tinta_usb"] == 1
    s.salvar_config("X", {"limite_almofada": "6000"})
    assert s.configs()["X"]["apelido"] == "Velha"


def test_demo_v02(tmp_path):
    store = Store(tmp_path / "d.db")
    configurar_demo(store)
    c = Coletor(store, FonteDemo())
    c.ler_uma_vez(forcar_rede=True)
    e = c.estado()
    imp = {p["nome"]: p for p in e["impressoras"]}
    l3250 = imp["EPSON L3250 Series"]
    assert l3250["online"] and [t["cor"] for t in l3250["tintas"]] == ["K", "C", "M", "Y"]
    assert 0 < l3250["almofada"]["percentual"] < 100
    g3110 = imp["Canon G3110 series"]
    assert g3110["tinta_estimada"] and g3110["tintas"][0]["estimado"]
    assert [d["modelo"] for d in e["sem_driver"]] == ["L1300 Series"]


def test_usb_desligada_fica_offline(tmp_path):
    class Fonte(FonteDemo):
        def usb(self):
            return [d for d in super().usb() if d["porta"] != "USB001"]

    c = Coletor(Store(tmp_path / "o.db"), Fonte())
    c.ler_uma_vez(forcar_rede=True)
    imp = {p["nome"]: p for p in c.estado()["impressoras"]}
    assert imp["EPSON L3250 Series"]["online"] is False
    assert imp["Canon G3110 series"]["online"] is True


def test_marcar_recarga_zera_estimativa(tmp_path):
    store = Store(tmp_path / "m.db")
    configurar_demo(store)
    store.marcar("Canon G3110 series", "recarga_em")
    c = Coletor(store, FonteDemo())
    c.ler_uma_vez(forcar_rede=True)
    g = next(p for p in c.estado()["impressoras"] if p["nome"] == "Canon G3110 series")
    assert all(t["percentual"] == 100 for t in g["tintas"])
