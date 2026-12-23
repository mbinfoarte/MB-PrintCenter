"""v0.5: manutenção Epson (leitura e reset da almofada) com backup e conferência."""
import json

import pytest

from mbprintcenter import manutencao as m
from mbprintcenter.coletor import Coletor
from mbprintcenter.demo import EepromDemo, FonteDemo
from mbprintcenter.store import Store


class Fake:
    def __init__(self, cfg, bloqueadas=(), nao_grava=()):
        self.mem = {a: 7 for a in range(0x800)}
        self.mem.update({48: 0x16, 49: 0x25, 47: 0, 50: 0x8C, 51: 0x02})
        self.bloqueadas = set(bloqueadas)
        self.nao_grava = set(nao_grava)
        self.gravacoes = []

    def ler(self, a):
        return None if a in self.bloqueadas else self.mem.get(a)

    def gravar(self, a, v):
        self.gravacoes.append((a, v))
        if a not in self.nao_grava:
            self.mem[a] = v
        return True

    def fechar(self):
        pass


def test_base_tem_os_modelos_do_lobo():
    assert m.achar_modelo("EPSON L4160 Series") == "L4160"
    assert m.achar_modelo("L4160 Wifi") == "L4160"
    assert m.achar_modelo("EPSON L4150 Series") == "L4150"
    assert m.achar_modelo("EPSON L3150 Series") == "L3150"
    # sem dados abertos: ficam bloqueados
    for t in ("EPSON L3250 Series", "EPSON L3210 Series", "EPSON L1300 Series", "Sublimação L4260", "EPSON WF-C5710 Series", "EPSON L3550"):
        assert m.achar_modelo(t) is None, t


def test_leitura_da_almofada():
    cfg = m.modelos()["L4160"]
    alm = m.ler_almofadas(Fake(cfg), cfg)
    assert alm[0]["tipo"] == "main_waste" and alm[0]["percentual"] == round(0x2516 / 109.13, 1)


def test_reset_faz_backup_grava_e_confere(tmp_path):
    cfg = m.modelos()["L4160"]
    f = Fake(cfg)
    r = m.resetar(f, cfg, "L4160", "EPSON L4160 Series", pasta=tmp_path)
    assert r["ok"], r
    for a, v in cfg["raw_waste_reset"].items():
        assert f.mem[a] == v
    assert r["depois"][0]["percentual"] == 0
    b = json.loads(open(r["backup"], encoding="utf-8").read())
    assert b["celulas"]["0030"] == 0x16  # valor antigo guardado
    # desfazer volta ao que era
    d = m.restaurar(f, cfg, r["backup"])
    assert d["ok"] and f.mem[48] == 0x16 and f.mem[49] == 0x25


def test_reset_nao_grava_nada_se_nao_consegue_ler(tmp_path):
    cfg = m.modelos()["L4160"]
    f = Fake(cfg, bloqueadas={54})
    r = m.resetar(f, cfg, "L4160", "x", pasta=tmp_path)
    assert not r["ok"] and f.gravacoes == []


def test_reset_para_se_a_gravacao_nao_pega(tmp_path):
    cfg = m.modelos()["L4160"]
    f = Fake(cfg, nao_grava={48})
    r = m.resetar(f, cfg, "L4160", "x", pasta=tmp_path)
    assert not r["ok"] and "0x0030" in r["erro"]


def test_commit_aplica_mascara(tmp_path):
    cfg = m.modelos()["ET-2812"]
    f = Fake(cfg)
    f.mem[0x100] = 0x11
    r = m.resetar(f, cfg, "ET-2812", "x", pasta=tmp_path)
    assert r["ok"] and f.mem[0x100] == 0x10


def test_coletor_demo_fluxo_completo(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "pasta_backups", lambda: tmp_path)
    EepromDemo._inst = None
    c = Coletor(Store(tmp_path / "t.db"), FonteDemo())
    c.ler_uma_vez(forcar_rede=True)
    lista = {p["nome"]: p for p in c.manutencao_lista()}
    assert lista["EPSON L4160 Series"]["suportado"] and lista["EPSON L4160 Series"]["canal"] == "rede"
    assert not lista["EPSON L3250 Series"]["suportado"] and lista["EPSON L3250 Series"]["epson"]
    with pytest.raises(ValueError):
        c.manutencao_resetar("EPSON L3250 Series")
    r = c.manutencao_ler("EPSON L4160 Series")
    assert r["serie"] == "X5NA012345" and r["almofadas"][0]["percentual"] > 80
    r = c.manutencao_resetar("EPSON L4160 Series")
    assert r["ok"] and r["depois"][0]["percentual"] == 0
    assert c.store.configs()["EPSON L4160 Series"]["almofada_em"]


def test_conexao_rede_monta_os_comandos():
    from epson_usb.epson_ctrl import SNMP_OID_PREFIX

    cfg = m.modelos()["L4160"]
    mem = {48: 0x16}

    class Cli:
        def get(self, oids):
            (oid,) = oids
            b = bytes(int(x) for x in oid[len(SNMP_OID_PREFIX) + 1:].split("."))
            assert b[:2] == b"||"
            p = b[4:]
            assert list(p[:2]) == cfg["read_key"]
            addr = p[5] | (p[6] << 8)
            if p[2] == 0x42:  # gravar
                mem[addr] = p[7]
                return {oid: b"@BDC PS\r\n||:42:OK;\x0c"}
            return {oid: b"@BDC PS\r\n||:EE:%04X%02X;\x0c" % (addr, mem.get(addr, 0))}

    con = m.ConexaoRede("1.2.3.4", cfg, cliente=Cli())
    assert con.ler(48) == 0x16
    assert con.gravar(48, 0) and con.ler(48) == 0
