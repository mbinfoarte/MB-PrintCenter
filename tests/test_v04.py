"""v0.4: a tela nunca fica sem resposta, mesmo se a montagem do estado quebrar."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from mbprintcenter.app import App, criar_handler
from mbprintcenter.app import testar_http as caminho_http
from mbprintcenter.coletor import Coletor
from mbprintcenter.demo import FonteDemo
from mbprintcenter.store import Store


def _coletor(tmp_path):
    c = Coletor(Store(tmp_path / "t.db"), FonteDemo())
    c.ler_uma_vez(forcar_rede=True)
    return c


def test_estado_com_falha_devolve_lista_do_windows(tmp_path, monkeypatch):
    c = _coletor(tmp_path)

    def quebra():
        raise RuntimeError("falha de teste")

    monkeypatch.setattr(c, "_estado", quebra)
    e = c.estado()
    assert e["impressoras"], "deveria mostrar as impressoras mesmo com erro"
    assert any("falha de teste" in x for x in e["erros"])
    assert len(e["todas_impressoras"]) == 6


def test_get_com_excecao_responde_500_em_json(tmp_path, monkeypatch):
    c = _coletor(tmp_path)
    app = App(c, 0)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), criar_handler(app))
    app.porta = srv.server_address[1]
    srv.RequestHandlerClass = criar_handler(app)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def quebra():
        raise ValueError("historico quebrado")

    monkeypatch.setattr(c.store, "por_dia", lambda *a, **k: quebra())
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{app.porta}/api/historico", headers={"X-MB-Token": app.token})
        try:
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5)
            assert False, "deveria dar 500"
        except urllib.error.HTTPError as e:
            assert e.code == 500
            assert "historico quebrado" in json.loads(e.read())["erro"]
    finally:
        srv.shutdown()


def test_testar_http_percorre_o_caminho_da_tela(tmp_path):
    r = caminho_http(_coletor(tmp_path))
    assert r["pagina"]["status"] == 200
    assert r["estado"]["status"] == 200 and r["estado"]["impressoras"] == 5
