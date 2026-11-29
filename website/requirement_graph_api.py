import json
import os

from flask import Blueprint, jsonify, request

from website.global_constants.file_name_consts import FileNameConsts
from website.requirement_graph import RequirementGraph

requirement_graph_api = Blueprint('requirement_graph_api', __name__)

_CACHE_NAME = "requirement_graph.json"
_loaded = {"path": None, "mtime": None, "graph": None}


def _cache_path():
    local = FileNameConsts.path_of_pkl + _CACHE_NAME
    pythonanywhere = FileNameConsts.pythonanywherecom_path_of_pkl + _CACHE_NAME
    return pythonanywhere if os.path.exists(pythonanywhere) else local


def _graph():
    """Load the cache written by build_graph.py, reloading it if the file changed. None if missing."""
    path = _cache_path()
    if not os.path.exists(path):
        return None
    mtime = os.path.getmtime(path)
    if _loaded["path"] != path or _loaded["mtime"] != mtime:
        with open(path, encoding="utf-8") as f:
            _loaded.update(path=path, mtime=mtime, graph=RequirementGraph(json.load(f)))
    return _loaded["graph"]


@requirement_graph_api.route('/course/<string:course_number>/requirement-graph')
def route_to_requirement_graph(course_number):
    """Cytoscape elements for the prerequisites and unlocked courses of one course.

    With ?expand=<course>&offset=<n> it instead returns the next page of courses unlocked by <course>."""
    graph = _graph()
    if graph is None:
        return jsonify(error="Requirement graph cache not found. Run build_graph.py first."), 404
    expand = request.args.get('expand')
    if expand:
        return jsonify(graph.expand_unlocks(expand, request.args.get('offset', 0, type=int)))
    return jsonify(graph.course_graph(course_number))
