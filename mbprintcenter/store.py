"""Banco local (SQLite) com o histórico de impressões e as configurações."""

from __future__ import annotations

import os
import sqlite3
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS eventos (
    record_id INTEGER PRIMARY KEY,
    evento INTEGER NOT NULL,
    tipo TEXT NOT NULL,
    quando TEXT NOT NULL,
    impressora TEXT NOT NULL,
    documento TEXT,
    usuario TEXT,
    computador TEXT,
    paginas INTEGER DEFAULT 0,
    bytes INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_eventos_imp_quando ON eventos(impressora, quando);
CREATE TABLE IF NOT EXISTS config_impressora (
    impressora TEXT PRIMARY KEY,
    apelido TEXT DEFAULT '',
    tipo_tinta TEXT DEFAULT '',
    alerta_min INTEGER DEFAULT 20,
    ip TEXT DEFAULT '',
    comunidade TEXT DEFAULT 'public'
);
CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT);
"""

CAMPOS_TEXTO = ("apelido", "tipo_tinta", "ip", "comunidade", "ml_tanque")
CAMPOS_INT = {"alerta_min": (0, 100), "tinta_usb": (0, 1), "rendimento_preto": (0, 1_000_000), "rendimento_cor": (0, 1_000_000), "limite_almofada": (0, 10_000_000)}
CAMPOS_CONFIG = CAMPOS_TEXTO + tuple(CAMPOS_INT)
MARCAS = ("recarga_em", "almofada_em")

# Colunas acrescentadas depois da v0.1 (o banco antigo é atualizado sozinho).
COLUNAS_NOVAS = {
    "tinta_usb": "INTEGER DEFAULT 1",
    "ml_tanque": "TEXT DEFAULT ''",
    "rendimento_preto": "INTEGER DEFAULT 0",
    "rendimento_cor": "INTEGER DEFAULT 0",
    "limite_almofada": "INTEGER DEFAULT 0",
    "recarga_em": "TEXT DEFAULT ''",
    "almofada_em": "TEXT DEFAULT ''",
}
PADRAO_CONFIG = {"apelido": "", "tipo_tinta": "", "alerta_min": 20, "ip": "", "comunidade": "public", "tinta_usb": 1,
                 "ml_tanque": "", "rendimento_preto": 0, "rendimento_cor": 0, "limite_almofada": 0, "recarga_em": "", "almofada_em": ""}


def pasta_dados() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    p = base / "MBPrintCenter"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def inicios_periodos(agora: datetime | None = None) -> dict[str, str]:
    """Início de hoje, da semana (segunda) e do mês, no horário local, em UTC."""
    agora = (agora or datetime.now()).astimezone()
    hoje = agora.replace(hour=0, minute=0, second=0, microsecond=0)
    semana = hoje - timedelta(days=hoje.weekday())
    mes = hoje.replace(day=1)
    return {"dia": _utc(hoje), "semana": _utc(semana), "mes": _utc(mes)}


class Store:
    def __init__(self, caminho: Path | str | None = None):
        self.caminho = str(caminho or pasta_dados() / "dados.db")
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.caminho, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(ESQUEMA)
        existentes = {r[1] for r in self._db.execute("PRAGMA table_info(config_impressora)")}
        for col, tipo in COLUNAS_NOVAS.items():
            if col not in existentes:
                self._db.execute(f"ALTER TABLE config_impressora ADD COLUMN {col} {tipo}")
        self._db.commit()

    # ------------------------------------------------------------- meta
    def meta(self, chave: str, padrao: str = "") -> str:
        with self._lock:
            r = self._db.execute("SELECT valor FROM meta WHERE chave=?", (chave,)).fetchone()
        return r[0] if r else padrao

    def set_meta(self, chave: str, valor: str) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO meta(chave, valor) VALUES(?, ?)", (chave, str(valor)))
            self._db.commit()

    # ---------------------------------------------------------- eventos
    def ultimo_record_id(self) -> int:
        with self._lock:
            r = self._db.execute("SELECT MAX(record_id) FROM eventos").fetchone()
        return int(r[0] or 0)

    def gravar_eventos(self, eventos: list[dict]) -> int:
        if not eventos:
            return 0
        cols = ("record_id", "evento", "tipo", "quando", "impressora", "documento", "usuario", "computador", "paginas", "bytes")
        with self._lock:
            cur = self._db.executemany(
                f"INSERT OR IGNORE INTO eventos({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                [tuple(e.get(c) for c in cols) for e in eventos],
            )
            self._db.commit()
            return cur.rowcount

    def contagens(self, agora: datetime | None = None) -> dict[str, dict]:
        """Por impressora: páginas e trabalhos impressos, erros e cancelados em dia/semana/mês."""
        ini = inicios_periodos(agora)
        out: dict[str, dict] = {}
        with self._lock:
            for periodo, desde in ini.items():
                rows = self._db.execute(
                    """
                    SELECT impressora,
                           SUM(CASE WHEN tipo='impresso' THEN paginas ELSE 0 END) AS paginas,
                           SUM(CASE WHEN tipo='impresso' THEN 1 ELSE 0 END) AS trabalhos,
                           SUM(CASE WHEN tipo='erro' THEN 1 ELSE 0 END) AS erros,
                           SUM(CASE WHEN tipo='cancelado' THEN 1 ELSE 0 END) AS cancelados
                    FROM eventos WHERE quando >= ? GROUP BY impressora
                    """,
                    (desde,),
                ).fetchall()
                for r in rows:
                    d = out.setdefault(r["impressora"], {})
                    d[periodo] = {k: int(r[k] or 0) for k in ("paginas", "trabalhos", "erros", "cancelados")}
        vazio = {"paginas": 0, "trabalhos": 0, "erros": 0, "cancelados": 0}
        for d in out.values():
            for periodo in ini:
                d.setdefault(periodo, dict(vazio))
        return out

    def por_dia(self, impressora: str | None = None, dias: int = 30) -> list[dict]:
        desde = _utc(datetime.now().astimezone() - timedelta(days=dias))
        q = "SELECT quando, tipo, paginas FROM eventos WHERE quando >= ?"
        args: list = [desde]
        if impressora:
            q += " AND impressora = ?"
            args.append(impressora)
        with self._lock:
            rows = self._db.execute(q, args).fetchall()
        dias_map: dict[str, dict] = {}
        for r in rows:
            local = datetime.strptime(r["quando"], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).astimezone()
            k = local.strftime("%Y-%m-%d")
            d = dias_map.setdefault(k, {"dia": k, "paginas": 0, "trabalhos": 0, "erros": 0})
            if r["tipo"] == "impresso":
                d["paginas"] += int(r["paginas"] or 0)
                d["trabalhos"] += 1
            elif r["tipo"] == "erro":
                d["erros"] += 1
        return sorted(dias_map.values(), key=lambda x: x["dia"])

    def recentes(self, impressora: str | None = None, limite: int = 100) -> list[dict]:
        q = "SELECT * FROM eventos"
        args: list = []
        if impressora:
            q += " WHERE impressora = ?"
            args.append(impressora)
        q += " ORDER BY quando DESC, record_id DESC LIMIT ?"
        args.append(int(limite))
        with self._lock:
            return [dict(r) for r in self._db.execute(q, args).fetchall()]

    # ----------------------------------------------------------- config
    def configs(self) -> dict[str, dict]:
        with self._lock:
            return {r["impressora"]: dict(r) for r in self._db.execute("SELECT * FROM config_impressora").fetchall()}

    def salvar_config(self, impressora: str, dados: dict) -> dict:
        atual = dict(PADRAO_CONFIG)
        atual.update({k: v for k, v in (self.configs().get(impressora) or {}).items() if v is not None})
        for k in CAMPOS_TEXTO:
            if k in dados:
                atual[k] = str(dados[k] or "").strip()[:120]
        for k, (lo, hi) in CAMPOS_INT.items():
            if k in dados:
                try:
                    v = int(str(dados[k]).strip() or 0)
                except ValueError:
                    v = 0
                atual[k] = max(lo, min(hi, v))
        if not atual.get("comunidade"):
            atual["comunidade"] = "public"
        self._gravar_config(impressora, atual)
        return atual

    def marcar(self, impressora: str, marca: str, quando: datetime | None = None) -> dict:
        """Registra agora (ou `quando`) como data da recarga ou do reset da almofada."""
        if marca not in MARCAS:
            raise ValueError("marca inválida")
        atual = dict(PADRAO_CONFIG)
        atual.update({k: v for k, v in (self.configs().get(impressora) or {}).items() if v is not None})
        atual[marca] = _utc(quando or datetime.now().astimezone())
        self._gravar_config(impressora, atual)
        return atual

    def _gravar_config(self, impressora: str, c: dict) -> None:
        cols = ("impressora",) + CAMPOS_CONFIG + MARCAS
        valores = [impressora] + [c.get(k, PADRAO_CONFIG.get(k)) for k in cols[1:]]
        with self._lock:
            self._db.execute(
                f"INSERT OR REPLACE INTO config_impressora({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                valores,
            )
            self._db.commit()

    def paginas_desde(self, impressora: str, desde_utc: str) -> int:
        with self._lock:
            r = self._db.execute(
                "SELECT COALESCE(SUM(paginas),0) FROM eventos WHERE impressora=? AND tipo='impresso' AND quando >= ?",
                (impressora, desde_utc or ""),
            ).fetchone()
        return int(r[0] or 0)
