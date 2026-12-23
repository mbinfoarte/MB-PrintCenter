"""Dados de demonstração (rode com --demo). Nada aqui toca impressora de verdade."""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from .snmp import cor_do_suprimento

_IMPRESSORAS = [
    {"nome": "EPSON L3250 Series", "porta": "USB001", "driver": "EPSON L3250 Series", "conexao": "usb", "ip": None},
    {"nome": "EPSON WF-C5710 Series", "porta": "IP_192.168.0.25", "driver": "EPSON WF-C5710 Series", "conexao": "rede", "ip": "192.168.0.25"},
    {"nome": "Canon G3110 series", "porta": "USB002", "driver": "Canon G3010 series", "conexao": "usb", "ip": None},
    {"nome": "KONICA MINOLTA bizhub C258", "porta": "192.168.0.40", "driver": "KONICA MINOLTA C368SeriesPCL", "conexao": "rede", "ip": "192.168.0.40"},
    {"nome": "EPSON L4160 Series", "porta": "IP_192.168.0.30", "driver": "EPSON L4160 Series", "conexao": "rede", "ip": "192.168.0.30"},
    {"nome": "Canon TM-200", "porta": "WSD-6f1c", "driver": "Canon TM-200", "conexao": "rede", "ip": "192.168.0.51"},
]

_TINTAS = {
    "192.168.0.25": [("Black Ink", 64), ("Cyan Ink", 41), ("Magenta Ink", 17), ("Yellow Ink", 72)],
    "192.168.0.30": [("Black Ink", 48), ("Cyan Ink", 66), ("Magenta Ink", 52), ("Yellow Ink", 39)],
    "192.168.0.40": [("Black Toner", 55), ("Cyan Toner", 80), ("Magenta Toner", 33), ("Yellow Toner", 12)],
}

_DOCS = ["Orçamento.pdf", "Foto 10x15.jpg", "Adesivo logo.png", "Cardápio.pdf", "Boleto.pdf", "Convite.pdf", "Banner A3.pdf"]


class FonteDemo:
    def __init__(self):
        self._eventos = self._gerar()

    def _gerar(self) -> list[dict]:
        rnd = random.Random(42)
        agora = datetime.now(timezone.utc)
        out, rid = [], 1000
        for d in range(45, -1, -1):
            dia = agora - timedelta(days=d)
            for p in _IMPRESSORAS:
                for _ in range(rnd.randint(2, 14)):
                    rid += 1
                    quando = dia.replace(hour=rnd.randint(11, 21), minute=rnd.randint(0, 59), second=rnd.randint(0, 59))
                    if quando > agora:
                        quando = agora - timedelta(minutes=rnd.randint(1, 300))
                    r = rnd.random()
                    tipo, ev = ("impresso", 307) if r < 0.92 else (("erro", 372) if r < 0.96 else ("cancelado", 310))
                    out.append(
                        {
                            "record_id": rid,
                            "evento": ev,
                            "tipo": tipo,
                            "quando": quando.strftime("%Y-%m-%dT%H:%M:%S"),
                            "impressora": p["nome"],
                            "documento": rnd.choice(_DOCS),
                            "usuario": "caixa",
                            "computador": "PC-CAIXA-01",
                            "paginas": rnd.choice([1, 1, 1, 2, 2, 3, 5, 10]) if tipo == "impresso" else 0,
                            "bytes": rnd.randint(20_000, 4_000_000),
                        }
                    )
        return out

    def impressoras(self):
        out = []
        for p in _IMPRESSORAS:
            offline = p["nome"] == "Canon TM-200"
            out.append(
                {
                    **p,
                    "local": "Loja",
                    "comentario": "",
                    "trabalhos_na_fila": 1 if p["nome"].startswith("Canon G3110") else 0,
                    "offline": offline,
                    "erro": False,
                    "textos": ["Offline"] if offline else ["Pronta"],
                }
            )
        return out

    def impressoras_todas(self):
        virtual = {"nome": "Microsoft Print to PDF", "porta": "PORTPROMPT:", "driver": "Microsoft Print To PDF", "conexao": "virtual", "ip": None,
                   "local": "", "comentario": "", "trabalhos_na_fila": 0, "offline": False, "erro": False, "textos": ["Pronta"]}
        return self.impressoras() + [virtual]

    def eventos(self, depois_de, nomes):
        return [e for e in self._eventos if e["record_id"] > depois_de]

    def log_ativo(self):
        return True

    def fila(self, nome):
        if nome.startswith("Canon G3110"):
            return [{"id": 12, "documento": "Adesivo logo.png", "usuario": "caixa", "paginas": 2, "status": "Sem papel", "erro": True}]
        return []

    def snmp(self, ip, comunidade):
        if ip not in _TINTAS:
            raise OSError("sem resposta")
        return {
            "descricao": "Equipamento de demonstração",
            "contador_paginas": 48213 if ip.endswith(".25") else 120554,
            "suprimentos": [
                {"descricao": d, "cor": cor_do_suprimento(d), "percentual": v, "tipo": "tinta"}
                for d, v in _TINTAS[ip]
            ],
        }

    def alcancavel(self, ip):
        return ip in _TINTAS

    def usb(self):
        return [
            {"caminho": r"\\?\usb#vid_04b8&pid_1186&mi_00#demo#{28d78fad-5a12-11d1-ae5b-0000f803a8c2}", "porta": "USB001", "vid": 0x04B8, "pid": 0x1186,
             "fabricante": "EPSON", "modelo": "L3250 Series", "descricao": "EPSON L3250 Series", "raiz": "demo-l3250"},
            {"caminho": r"\\?\usb#vid_04a9&pid_1105#demo#{28d78fad-5a12-11d1-ae5b-0000f803a8c2}", "porta": "USB002", "vid": 0x04A9, "pid": 0x1105,
             "fabricante": "Canon", "modelo": "G3010 series", "descricao": "Canon G3010 series", "raiz": "demo-g3110"},
            {"caminho": r"\\?\usb#vid_04b8&pid_1170#demo#{28d78fad-5a12-11d1-ae5b-0000f803a8c2}", "porta": "USB003", "vid": 0x04B8, "pid": 0x1170,
             "fabricante": "EPSON", "modelo": "L1300 Series", "descricao": "EPSON L1300 Series", "raiz": "demo-l1300"},
        ]

    def tinta_usb(self, caminho):
        if "04b8&pid_1186" not in caminho:
            return {"tintas": [], "status": None, "erro": "sem resposta", "bruto": ""}
        return {
            "status": "Pronta", "erro": None, "bruto": "",
            "tintas": [
                {"cor": c, "descricao": d, "percentual": v, "tipo": "tinta"}
                for c, d, v in (("K", "Preto", 58), ("C", "Ciano", 70), ("M", "Magenta", 15), ("Y", "Amarelo", 44))
            ],
        }

    def pagina_teste(self, nome):
        pass

    def conexao_manutencao(self, impressora, dispositivo_usb, cfg, ip, comunidade):
        if "L4160" not in impressora.get("nome", ""):
            raise ConnectionError("sem resposta (demonstração)")
        return EepromDemo.compartilhada()

    def ativar_log(self):
        pass


def configurar_demo(store) -> None:
    """Cadastro de exemplo para a demonstração mostrar todas as barras."""
    from datetime import datetime, timedelta

    store.salvar_config("EPSON L3250 Series", {"apelido": "Epson do balcão", "tipo_tinta": "Corante (dye)", "ml_tanque": "65 ml cada cor", "limite_almofada": 6000})
    store.marcar("EPSON L3250 Series", "almofada_em", datetime.now().astimezone() - timedelta(days=40))
    store.salvar_config("Canon G3110 series", {"tipo_tinta": "Pigmentada (preto) + corante (cores)", "ml_tanque": "135 ml preto · 70 ml cores", "rendimento_preto": 6000, "rendimento_cor": 7000, "limite_almofada": 5000})
    store.marcar("Canon G3110 series", "recarga_em", datetime.now().astimezone() - timedelta(days=30))
    store.salvar_config("EPSON WF-C5710 Series", {"tipo_tinta": "Pigmentada", "ip": "192.168.0.25"})


class EepromDemo:
    """Memória falsa de uma L4160 para a tela Manutenção no modo demonstração."""

    _inst = None

    @classmethod
    def compartilhada(cls):
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def __init__(self):
        self.mem = {a: 0 for a in range(0x800)}
        # almofada principal ~87%, sem margem ~40%
        self.mem.update({48: 0x16, 49: 0x25, 47: 0x00, 50: 0x8C, 51: 0x02, 54: 0x5E, 55: 0x5E})
        for i, ch in enumerate("X5NA012345"):
            self.mem[1604 + i] = ord(ch)

    def ler(self, addr):
        return self.mem.get(addr)

    def gravar(self, addr, valor):
        self.mem[addr] = valor
        return True

    def fechar(self):
        pass
