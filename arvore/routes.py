"""Flask blueprint for /arvoredaamizade (page + JSON API). Registered in build.py."""
import os

from flask import Blueprint, jsonify, request, send_from_directory

from .store import ApiError, store

bp = Blueprint("arvore", __name__, url_prefix="/arvoredaamizade")
HERE = os.path.dirname(os.path.abspath(__file__))
STATIC_FILES = {"index.html", "style.css", "app.js"}


@bp.errorhandler(ApiError)
def api_error(e):
    return jsonify(error=e.message), e.status


def body():
    if request.content_length and request.content_length > 8 * 1024:
        raise ApiError(413, "Request too large.")
    return request.get_json(silent=True) or {}


@bp.get("/api/nodes")
def list_nodes():
    return jsonify(store.list())


@bp.post("/api/nodes")
def create_node():
    return jsonify(store.create(body())), 201


@bp.put("/api/nodes/<node_id>")
def edit_node(node_id):
    return jsonify(store.edit(node_id, body()))


@bp.delete("/api/nodes/<node_id>")
def delete_node(node_id):
    return jsonify(store.delete(node_id))


@bp.post("/api/merge")
def merge_nodes():
    b = body()
    return jsonify(store.merge(b.get("first"), b.get("second")))


@bp.get("/")
def page():
    return send_from_directory(HERE, "index.html", max_age=0)


@bp.get("/<name>")
def static_file(name):
    if name not in STATIC_FILES:
        raise ApiError(404, "Not found.")
    return send_from_directory(HERE, name, max_age=0)
