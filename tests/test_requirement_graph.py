import pytest

from website.requirement_graph import RequirementGraph, build_cache

COLUMNS = {"mandatory": "MAND", "recommended": ["REC"], "not_applicable": "NAT"}

LIVE = {"01001": "Math", "02001": "Programming A", "02002": "Programming B", "02101": "Databases",
        "02102": "Advanced databases", "02200": "Legacy dependent", "03001": "Standalone",
        "04001": "Cycle one", "04002": "Cycle two"}
RETIRED = {"02999": "Old programming"}

ROWS = [
    ("01001", {}),
    ("02001", {"NAT": "02002"}),
    ("02002", {}),
    ("02101", {"MAND": "02001"}),
    ("02102", {"REC": "02101 and 01001"}),
    ("02200", {"MAND": "02999"}),
    ("03001", {}),
    ("04001", {"REC": "04002"}),
    ("04002", {"REC": "04001"}),
]


@pytest.fixture(scope="module")
def graph():
    cache = build_cache(ROWS, LIVE, RETIRED, {c: "Dept" for c in LIVE}, COLUMNS)
    return RequirementGraph(cache)


def by_course(result):
    return {n["data"]["course"]: n for n in result["nodes"] if n["data"].get("course")}


def edge_pairs(result):
    return {(e["data"]["source"], e["data"]["target"], e["data"]["kind"]) for e in result["edges"]}


def test_course_without_edges_has_no_graph(graph):
    assert graph.course_graph("03001")["empty"]


def test_root_course_only_shows_what_it_unlocks(graph):
    result = graph.course_graph("01001")
    assert ("01001", "02102", "recommended") in edge_pairs(result)
    assert all(e["data"]["target"] != "01001" for e in result["edges"])


def test_not_applicable_together_courses_become_a_pick_one_group(graph):
    result = graph.course_graph("02101")
    nodes = by_course(result)
    group = next(n for n in result["nodes"] if "group" in n["classes"])
    assert nodes["02001"]["data"]["parent"] == group["data"]["id"]
    assert nodes["02002"]["data"]["parent"] == group["data"]["id"]
    assert "inferred" not in nodes["02001"]["classes"]  # stated in the prerequisite text
    assert "inferred" in nodes["02002"]["classes"]  # only equivalent via "Not applicable together with"
    assert (group["data"]["id"], "02101", "mandatory") in edge_pairs(result)


def test_unlocked_course_is_linked_and_shows_alternatives_of_the_prerequisite(graph):
    result = graph.course_graph("02001")
    assert ("02001", "02101", "mandatory") in edge_pairs(result)
    alt = next(n for n in result["nodes"] if "alt" in n["classes"].split())
    assert by_course(result)["02002"]["data"]["parent"] == alt["data"]["id"]


def test_prerequisites_recurse_to_the_root(graph):
    result = graph.course_graph("02102")
    assert {"02101", "01001", "02001"} <= set(by_course(result))
    assert next(e for e in result["edges"] if e["data"]["target"] == "02102")["data"]["kind"] == "recommended"


def test_retired_prerequisite_is_kept_greyed_out(graph):
    node = by_course(graph.course_graph("02200"))["02999"]
    assert "retired" in node["classes"]
    assert node["data"]["name"] == "Old programming"


def test_retired_courses_are_not_drawn_beside_offered_alternatives():
    rows = [("02300", {"MAND": "02001/02999"}), ("02001", {})]
    cache = build_cache(rows, {"02300": "Dependent", "02001": "Programming A"}, RETIRED, {}, COLUMNS)
    result = RequirementGraph(cache).course_graph("02300")
    assert set(by_course(result)) == {"02300", "02001"}
    assert not any("group" in n["classes"] for n in result["nodes"])  # a single offered course needs no box


def test_large_groups_show_three_courses_and_a_expandable_more_node():
    codes = [f"05{i:03d}" for i in range(6)]
    rows = [("05100", {"MAND": "/".join(codes)})] + [(c, {}) for c in codes]
    names = {c: c for c in codes + ["05100"]}
    result = RequirementGraph(build_cache(rows, names, {}, {}, COLUMNS)).course_graph("05100")
    more = next(n for n in result["nodes"] if "more-members" in n["classes"])
    assert len(by_course(result)) == 1 + 3
    assert len(more["data"]["hidden"]) == 3


def test_prerequisites_of_alternatives_share_a_box_but_not_with_their_parents():
    rows = [("00001", {"MAND": "00002/00003"}), ("00002", {"MAND": "00004"}), ("00003", {"MAND": "00005"}),
            ("00004", {}), ("00005", {})]
    names = {c: c for c, _ in rows}
    result = RequirementGraph(build_cache(rows, names, {}, {}, COLUMNS)).course_graph("00001")
    parents = {n["data"]["course"]: n["data"].get("parent") for n in result["nodes"] if "course" in n["data"]}
    assert len({parents["00002"], parents["00003"]}) == 1  # B and C pick one
    assert parents["00004"] == parents["00005"]  # B1 and C1 are alternatives to each other
    assert parents["00004"] != parents["00002"]  # but not grouped with their parents

def test_cycles_terminate(graph):
    result = graph.course_graph("04001")
    assert not result["empty"]
    assert len(result["edges"]) <= 2
