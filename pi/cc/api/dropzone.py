from flask import Blueprint, jsonify, request, send_file

from ..ctx import get_ctx
from ..services import netutil
from . import body

bp = Blueprint("dropzone", __name__)


@bp.post("/api/dropzone/upload")
def upload():
    files = request.files.getlist("file") or request.files.getlist("files")
    if not files:
        return jsonify({"ok": False, "erro": "nenhum arquivo (campo multipart 'file')"}), 400
    drop, out = get_ctx().drop, []
    for f in files[:10]:
        r = drop.save(f)
        out.append(r)
        if not r["ok"]:
            return jsonify({"ok": False, "erro": r["detalhe"], "salvos": [x for x in out if x["ok"]]}), r["status"]
    return jsonify({"ok": True, "salvos": out})


@bp.get("/api/dropzone/files")
def files():
    return jsonify({"ok": True, **get_ctx().drop.list()})


@bp.get("/api/dropzone/download/<fid>")
def download(fid):
    found = get_ctx().drop.path_of(fid)
    if not found:
        return jsonify({"ok": False, "erro": "arquivo não encontrado"}), 404
    path, name = found
    return send_file(path, as_attachment=True, download_name=name, mimetype="application/octet-stream")


@bp.delete("/api/dropzone/clear")
def clear():
    return jsonify(get_ctx().drop.clear(board=request.args.get("prancheta") == "1"))


@bp.get("/api/dropzone/clipboard")
def board():
    return jsonify({"ok": True, "itens": get_ctx().drop.board()})


@bp.post("/api/dropzone/clipboard")
def board_add():
    r = get_ctx().drop.board_add(str(body().get("texto", "")))
    return jsonify(r), (200 if r["ok"] else 400)


@bp.delete("/api/dropzone/clipboard/<int:bid>")
def board_del(bid):
    ok = get_ctx().drop.board_delete(bid)
    return jsonify({"ok": ok}), (200 if ok else 404)


@bp.get("/api/dropzone/qr")
def qr():
    """QR dinâmico (SVG) para o celular abrir a Dropzone. Se houver CC_DROP_TOKEN ele vai no #fragmento
    (nunca enviado ao servidor) e libera SÓ a Dropzone no aparelho que escanear."""
    c = get_ctx().cfg
    base = c.public_url or (f"http://{netutil.lan_ip()}:{c.port}" if netutil.lan_ip() else "")
    if not base:
        return jsonify({"ok": False, "erro": "IP da Pi desconhecido: defina CC_PUBLIC_URL"}), 409
    url = f"{base}/#drop={c.tokens['drop']}" if c.tokens["drop"] else f"{base}/#dropzone"
    try:
        import segno
    except ImportError:
        return jsonify({"ok": False, "erro": "pacote segno não instalado (pip install -r requirements.txt)"}), 501
    svg = segno.make(url, error="m").svg_inline(scale=1, border=2, dark="#000000", light="#ffffff", omitsize=True)
    return jsonify({"ok": True, "endereco": base, "convidado": bool(c.tokens["drop"]), "svg": svg})
