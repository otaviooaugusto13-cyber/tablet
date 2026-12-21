from flask import Blueprint, jsonify

from ..ctx import get_ctx
from ..services import console
from . import body

bp = Blueprint("console", __name__)


@bp.post("/api/console/exec")
def exec_():
    return jsonify(console.execute(get_ctx(), str(body().get("comando", ""))))
