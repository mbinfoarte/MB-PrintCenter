"""Manutenção Epson: leitura e reset dos contadores da almofada (waste ink).

Só usa dados abertos: a tabela de modelos vem do projeto epson_print_conf
(EUPL-1.2, ver dados/LICENCA-*). O transporte USB é a biblioteca epson-usb (MIT)
e o de rede é o nosso cliente SNMP. Nada de Adjustment Program, Service Tool ou
keygen.

Regras de segurança:
- só modelos que estão na tabela; o resto fica bloqueado;
- antes de gravar, lê e salva um backup (banco 0 inteiro + células do reset);
- se alguma célula do reset não puder ser lida, não grava nada;
- cada gravação é conferida lendo de volta;
- o backup pode ser restaurado pelo próprio programa.
"""

from __future__ import annotations

import json
import logging
import re
import sys
import threading
from datetime import datetime
from pathlib import Path

log = logging.getLogger("mbprintcenter.manutencao")

#: Um canal USB por vez (a leitura de tinta do coletor usa o mesmo).
LOCK_USB = threading.Lock()

TIPOS_ALMOFADA = (
    ("main_waste", "Almofada principal"),
    ("borderless_waste", "Almofada sem margem"),
    ("first_waste", "Almofada 1"),
    ("second_waste", "Almofada 2"),
    ("third_waste", "Almofada 3"),
)


# ------------------------------------------------------------------ modelos


def _arquivo_modelos() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "mbprintcenter" / "dados" / "epson_modelos.json"


_MODELOS: dict | None = None


def modelos() -> dict:
    global _MODELOS
    if _MODELOS is None:
        dados = json.loads(_arquivo_modelos().read_text(encoding="utf-8"))
        _MODELOS = {nome: _normalizar_cfg(c) for nome, c in dados["modelos"].items()}
    return _MODELOS


def _normalizar_cfg(c: dict) -> dict:
    cfg = dict(c)
    cfg["raw_waste_reset"] = {int(k): int(v) for k, v in c["raw_waste_reset"].items()}
    cfg["waste_reset_commit"] = {int(k): int(v) for k, v in (c.get("waste_reset_commit") or {}).items()}
    serial = c.get("serial_number") or []
    if serial and isinstance(serial[0], list):  # alguns modelos têm duas faixas: usa a primeira
        serial = serial[0]
    cfg["serial_number"] = [int(x) for x in serial]
    return cfg


def _norm(texto: str) -> str:
    t = (texto or "").upper().replace("-", "")
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", t).split())


def achar_modelo(*textos: str) -> str | None:
    """Acha o modelo da tabela pelo nome do driver, da impressora ou do ID USB.

    Compara pelo código inteiro: "L4160" não casa com "L41600" nem "L416"."""
    nomes = sorted(modelos(), key=len, reverse=True)
    for texto in textos:
        alvo = _norm(texto)
        if not alvo:
            continue
        for nome in nomes:
            if re.search(r"(?<![A-Z0-9])" + re.escape(_norm(nome)) + r"(?![A-Z0-9])", alvo):
                return nome
    return None


def codigo_do_modelo(*textos: str) -> str:
    """Só para mostrar: o código que parece o modelo Epson (L3250, WF-C5710...)."""
    for t in textos:
        m = re.search(r"\b((?:L|ET|XP|WF|M|EW|SC)-?[A-Z]?\d{3,5}[A-Z]?)\b", (t or "").upper())
        if m:
            return m.group(1)
    return ""


# ------------------------------------------------------------------ conexões


def _chave_escrita(cfg: dict) -> bytes:
    # Mesma codificação do epson_print_conf (cada byte + 1).
    return bytes(0 if b == 0 else b + 1 for b in cfg["write_key"].encode("latin-1"))


class ConexaoUsb:
    """Canal de controle USB (D4/EPSON-CTRL) pela biblioteca epson-usb."""

    def __init__(self, caminho: str, cfg: dict, transporte=None):
        from epson_usb.d4 import Timeouts
        from epson_usb.printer import EpsonUsbPrinter

        from .tinta_usb import caminhos_candidatos

        erros = []
        alvos = [transporte] if transporte is not None else caminhos_candidatos(caminho)
        self.p = None
        for alvo in alvos:
            try:
                if transporte is None:
                    from epson_usb.backends.usbprint_win import WindowsUsbPrintTransport

                    t = WindowsUsbPrintTransport(alvo)
                    t.open()
                else:
                    t = alvo
                p = EpsonUsbPrinter(read_key=cfg["read_key"], write_key=_chave_escrita(cfg), transport=t, timeouts=Timeouts())
                self.p = p
                break
            except Exception as e:
                erros.append(f"{type(e).__name__}: {e}")
        if self.p is None:
            raise ConnectionError("não abriu o canal USB: " + "; ".join(erros))

    def ler(self, addr: int) -> int | None:
        return self.p.read_cell(addr)

    def gravar(self, addr: int, valor: int) -> bool:
        return bool(self.p.write_eeprom(addr, valor, label="mbprintcenter"))

    def fechar(self) -> None:
        try:
            self.p.close()
        except Exception:
            pass


class ConexaoRede:
    """Mesmos comandos, dentro de um GET SNMP (como o epson_print_conf faz)."""

    def __init__(self, ip: str, cfg: dict, comunidade: str = "public", cliente=None):
        from . import snmp

        self.cfg = cfg
        self.c = cliente or snmp.Client(ip, comunidade, timeout=3, retries=2)

    def _pedir(self, comando: str, payload: bytes):
        from epson_usb.epson_ctrl import snmp_oid

        oid = snmp_oid(comando, payload)
        r = self.c.get([oid])
        v = next(iter(r.values()), None)
        return bytes(v) if isinstance(v, (bytes, bytearray)) else None

    def ler(self, addr: int) -> int | None:
        from epson_usb.epson_ctrl import eeprom_read_payload, parse_eeprom_reply

        r = parse_eeprom_reply(self._pedir("||", eeprom_read_payload(self.cfg["read_key"], addr)) or b"")
        if r is None or r[0] != addr:
            return None
        return r[1]

    def gravar(self, addr: int, valor: int) -> bool:
        from epson_usb.epson_ctrl import eeprom_write_payload, write_confirmed

        return write_confirmed(self._pedir("||", eeprom_write_payload(self.cfg["read_key"], _chave_escrita(self.cfg), addr, valor)))

    def fechar(self) -> None:
        pass


# ------------------------------------------------------------------ leituras


def ler_almofadas(con, cfg: dict) -> list[dict]:
    out = []
    for chave, rotulo in TIPOS_ALMOFADA:
        w = cfg.get(chave)
        if not w:
            continue
        bytes_ = [con.ler(a) for a in w["oids"]]
        if any(b is None for b in bytes_):
            out.append({"tipo": chave, "nome": rotulo, "percentual": None, "erro": "não consegui ler"})
            continue
        valor = 0
        for b in reversed(bytes_):
            valor = (valor << 8) | b
        out.append({"tipo": chave, "nome": rotulo, "percentual": round(valor / w["divider"], 1), "bruto": valor})
    return out


def ler_serie(con, cfg: dict) -> str:
    chars = []
    for a in cfg.get("serial_number") or []:
        v = con.ler(a)
        if v is not None and 32 <= v < 127:
            chars.append(chr(v))
    return "".join(chars).strip()


def enderecos_do_reset(cfg: dict) -> list[int]:
    return sorted(set(cfg["raw_waste_reset"]) | set(cfg["waste_reset_commit"]))


def ler_tudo(con, cfg: dict) -> dict:
    return {"almofadas": ler_almofadas(con, cfg), "serie": ler_serie(con, cfg)}


# ------------------------------------------------------------------ backup e reset


def pasta_backups() -> Path:
    from .store import pasta_dados

    p = pasta_dados() / "backups-eeprom"
    p.mkdir(parents=True, exist_ok=True)
    return p


def fazer_backup(con, cfg: dict, modelo: str, impressora: str, pasta: Path | None = None) -> tuple[Path, dict]:
    """Banco 0 inteiro + células do reset fora dele. Grava num JSON e devolve as células lidas."""
    addrs = sorted(set(range(0x100)) | set(enderecos_do_reset(cfg)) | {a for k, _ in TIPOS_ALMOFADA if cfg.get(k) for a in cfg[k]["oids"]})
    celulas = {a: con.ler(a) for a in addrs}
    dados = {
        "programa": "MB PrintCenter",
        "quando": datetime.now().isoformat(timespec="seconds"),
        "impressora": impressora,
        "modelo": modelo,
        "serie": "".join(chr(celulas[a]) if celulas.get(a) is not None and 32 <= celulas[a] < 127 else "" for a in cfg.get("serial_number") or []).strip()
        if all(a in celulas for a in cfg.get("serial_number") or [])
        else "",
        "celulas": {f"{a:04X}": v for a, v in celulas.items()},
    }
    pasta = pasta or pasta_backups()
    nome = re.sub(r"[^A-Za-z0-9]+", "_", f"{modelo}_{impressora}")[:50]
    arq = pasta / f"backup-{nome}-{datetime.now():%Y%m%d-%H%M%S}.json"
    arq.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
    return arq, celulas


def resetar(con, cfg: dict, modelo: str, impressora: str, pasta: Path | None = None) -> dict:
    """Backup, confere, grava, confere de novo. Devolve o relatório."""
    antes = ler_almofadas(con, cfg)
    arq, celulas = fazer_backup(con, cfg, modelo, impressora, pasta)
    faltando = [a for a in enderecos_do_reset(cfg) if celulas.get(a) is None]
    if faltando:
        return {
            "ok": False,
            "erro": "A impressora não deixou ler a memória ("
            + ", ".join(f"0x{a:04X}" for a in faltando[:6])
            + "). Nada foi gravado. Isso acontece em firmware bloqueado ou modelo diferente do detectado.",
            "backup": str(arq),
            "antes": antes,
        }
    gravadas = []
    for addr, valor in sorted(cfg["raw_waste_reset"].items()):
        if celulas.get(addr) == valor:
            continue
        if not con.gravar(addr, valor) or con.ler(addr) != valor:
            return {"ok": False, "erro": f"A gravação em 0x{addr:04X} não foi confirmada. Use 'Desfazer' para voltar ao backup.", "backup": str(arq), "gravadas": gravadas, "antes": antes}
        gravadas.append(addr)
    for addr, mascara in sorted(cfg["waste_reset_commit"].items()):
        atual = con.ler(addr)
        if atual is None:
            return {"ok": False, "erro": f"Não consegui ler 0x{addr:04X} para concluir o reset.", "backup": str(arq), "gravadas": gravadas, "antes": antes}
        novo = atual & mascara
        if novo != atual:
            if not con.gravar(addr, novo) or con.ler(addr) != novo:
                return {"ok": False, "erro": f"A conclusão do reset em 0x{addr:04X} não foi confirmada.", "backup": str(arq), "gravadas": gravadas, "antes": antes}
            gravadas.append(addr)
    return {"ok": True, "backup": str(arq), "gravadas": gravadas, "antes": antes, "depois": ler_almofadas(con, cfg)}


def restaurar(con, cfg: dict, arquivo: str | Path) -> dict:
    """Volta as células do reset para o que está no backup (faz um backup do estado atual antes)."""
    dados = json.loads(Path(arquivo).read_text(encoding="utf-8"))
    celulas = {int(k, 16): v for k, v in dados["celulas"].items()}
    falhas, escritas = [], 0
    for addr in enderecos_do_reset(cfg):
        v = celulas.get(addr)
        if v is None:
            falhas.append(addr)
            continue
        if con.ler(addr) == v:
            continue
        if con.gravar(addr, v) and con.ler(addr) == v:
            escritas += 1
        else:
            falhas.append(addr)
    return {"ok": not falhas, "escritas": escritas, "falhas": [f"0x{a:04X}" for a in falhas], "depois": ler_almofadas(con, cfg)}


def listar_backups(impressora: str | None = None) -> list[dict]:
    out = []
    for f in sorted(pasta_backups().glob("backup-*.json"), reverse=True)[:50]:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if impressora and d.get("impressora") != impressora:
            continue
        out.append({"arquivo": str(f), "nome": f.name, "quando": d.get("quando"), "modelo": d.get("modelo"), "impressora": d.get("impressora")})
    return out
