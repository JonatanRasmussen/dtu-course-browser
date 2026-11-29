"""Build and query the course requirement graph.

build_cache() turns the scraped prerequisite text into a small JSON-serialisable dict (done offline by
build_graph.py). RequirementGraph walks that cache for one course and returns Cytoscape.js elements.
"""
import re
from collections import Counter

from website.requirement_parser import parse_requirements, COURSE_NUMBER

MANDATORY = "mandatory"
RECOMMENDED = "recommended"
UNLOCK_PAGE_SIZE = 15
NESTED_UNLOCK_PAGE_SIZE = 5
MAX_GROUP_MEMBERS = 3  # larger "pick one" groups show a "+N more" node that expands them
DEFAULT_UNLOCK_DEPTH = 2

# Fixed categorical palette, indexed by the 2-digit department prefix of the course number
PALETTE = ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948",
           "#b07aa1", "#ff9da7", "#9c755f", "#17becf", "#8c564b", "#bcbd22"]
UNKNOWN_COLOR = "#9e9e9e"


def department_of(course):
    return str(course)[:2]


def department_color(prefix):
    return PALETTE[int(prefix) % len(PALETTE)] if prefix.isdigit() else UNKNOWN_COLOR


# ----------------------------------------------------------------------------- cache building

def build_cache(info_rows, live_names, retired_names, institutes, columns):
    """Create the cache dict.

    info_rows: iterable of (course, row) where row maps raw DTU column names to text.
    live_names / retired_names: {course: name}. institutes: {course: department name}.
    columns: dict with the raw column names under 'mandatory', 'recommended' (list) and 'not_applicable'.
    """
    requirements = {}
    equivalent_pairs = set()
    known = set(live_names) | set(retired_names)
    ambiguous_courses = []

    for course, row in info_rows:
        course = str(course)
        mandatory = _clauses(row.get(columns["mandatory"]), course)
        recommended = []
        for column in columns["recommended"]:
            recommended += _clauses(row.get(column), course)
        mandatory_sets = {frozenset(c) for c in mandatory}
        recommended = [c for c in _dedupe(recommended) if frozenset(c) not in mandatory_sets]
        if mandatory or recommended:
            requirements[course] = {MANDATORY: [list(c) for c in mandatory],
                                    RECOMMENDED: [list(c) for c in recommended]}
        if any(parse_requirements(row.get(c)).ambiguous
               for c in [columns["mandatory"], *columns["recommended"]]):
            ambiguous_courses.append(course)
        # "Not applicable together with" means: pick at most one of these, i.e. they are equivalent
        for other in _flat_numbers(row.get(columns["not_applicable"])):
            if other != course and other in known:
                equivalent_pairs.add((course, other))
                equivalent_pairs.add((other, course))

    equivalents = {}
    for a, b in sorted(equivalent_pairs):
        equivalents.setdefault(a, []).append(b)

    referenced = set(requirements) | set(equivalents)
    for rule in requirements.values():
        for clause in rule[MANDATORY] + rule[RECOMMENDED]:
            referenced.update(clause)
    names = {c: {"name": n, "retired": False} for c, n in live_names.items()}
    for c in referenced - set(names):
        names[c] = {"name": retired_names.get(c, ""), "retired": True, "unknown": c not in retired_names}

    return {"names": names, "requirements": requirements, "equivalents": equivalents,
            "departments": _department_names(institutes), "ambiguous_courses": ambiguous_courses}


def _clauses(text, course):
    clauses = []
    for clause in parse_requirements(text).clauses:
        clause = tuple(c for c in clause if c != course)
        if clause:
            clauses.append(clause)
    return _dedupe(clauses)


def _dedupe(clauses):
    seen, out = set(), []
    for clause in clauses:
        if frozenset(clause) not in seen:
            seen.add(frozenset(clause))
            out.append(clause)
    return out


def _flat_numbers(text):
    if not isinstance(text, str):
        return []
    return list(dict.fromkeys(re.findall(rf"(?<!\d){COURSE_NUMBER}(?!\d)", text.replace("\u00ad", ""))))


def _department_names(institutes):
    by_prefix = {}
    for course, institute in institutes.items():
        if institute:
            by_prefix.setdefault(department_of(course), Counter())[institute] += 1
    return {prefix: counts.most_common(1)[0][0] for prefix, counts in by_prefix.items()}


# ----------------------------------------------------------------------------- graph walking

class RequirementGraph:
    def __init__(self, cache):
        self.names = cache.get("names", {})
        self.requirements = cache.get("requirements", {})
        self.equivalents = cache.get("equivalents", {})
        self.departments = cache.get("departments", {})
        self._reverse = self._build_reverse()

    def groups(self, course):
        """Requirement groups of a course as (kind, [(member, inferred)]). Mandatory wins over recommended."""
        rule = self.requirements.get(course)
        if not rule:
            return []
        groups, seen = [], set()
        for kind in (MANDATORY, RECOMMENDED):
            for clause in rule.get(kind, []):
                members = [(c, False) for c in clause if c != course]
                for c in clause:
                    for alt in self.equivalents.get(c, []):
                        if alt != course and alt not in clause and alt not in (m for m, _ in members):
                            members.append((alt, True))
                key = frozenset(m for m, _ in members)
                if members and key not in seen:
                    seen.add(key)
                    groups.append((kind, members))
        return groups

    def _is_retired(self, course):
        return self.names.get(course, {"retired": True}).get("retired", False)

    def _live_if_any(self, members):
        """Retired courses are only drawn when nothing offered could replace them."""
        live = [(m, inf) for m, inf in members if not self._is_retired(m)]
        return live or members

    def _build_reverse(self):
        reverse = {}
        for course in self.requirements:
            for kind, members in self.groups(course):
                for member, _ in members:
                    reverse.setdefault(member, []).append((course, kind, members))
        return reverse

    def unlocks(self, course):
        """Courses that list `course` (or an equivalent) in a requirement, one entry per course."""
        best = {}
        for requirer, kind, members in self._reverse.get(course, []):
            if requirer == course:
                continue
            if requirer not in best or (kind == MANDATORY and best[requirer][0] != MANDATORY):
                best[requirer] = (kind, members)
        return [(r, *best[r]) for r in sorted(best)]

    def course_graph(self, course, unlock_depth=DEFAULT_UNLOCK_DEPTH):
        if course not in self.names:
            return _empty()
        elements = _Elements(self)
        elements.add_course(course, role="selected")
        self._walk_prereqs(elements, course, course, {course})
        elements.prereq_courses = set(elements.courses)
        self._walk_unlocks(elements, course, course, unlock_depth, offset=0)
        return elements.result()

    def expand_unlocks(self, course, offset):
        """Next page of unlocks for a course, used when the user clicks a "+N more" badge."""
        if course not in self.names:
            return _empty()
        elements = _Elements(self)
        elements.add_course(course, role="unlock")
        self._walk_unlocks(elements, course, course, depth=1, offset=offset)
        return elements.result()

    def _walk_prereqs(self, elements, course, node_id, path):
        self._walk_level(elements, [(course, node_id)], path)

    def _walk_level(self, elements, owners, path):
        """Draw the prerequisites of sibling courses (alternatives of one group, or a lone course).

        Prerequisites of different siblings are alternatives for progressing, so they share a box
        when each sibling has a single requirement or when their members overlap."""
        entries = []  # [kind, members, owner node ids, owner count]
        single = {}
        for course, node_id in owners:
            found = self.groups(course)
            for kind in (MANDATORY, RECOMMENDED):
                single[(node_id, kind)] = sum(1 for k, _ in found if k == kind) == 1
            for kind, members in found:
                members = self._live_if_any([(m, inf) for m, inf in members if m not in path])
                if members:
                    entries.append({"kind": kind, "members": members, "owners": [node_id],
                                    "single": single[(node_id, kind)]})
        merged = []
        for entry in entries:
            target = None
            for other in merged:
                if other["kind"] != entry["kind"] or set(other["owners"]) & set(entry["owners"]):
                    continue
                overlap = {m for m, _ in other["members"]} & {m for m, _ in entry["members"]}
                if overlap or (other["single"] and entry["single"]):
                    target = other
                    break
            if target is None:
                merged.append(entry)
                continue
            have = {m for m, _ in target["members"]}
            for m, inf in entry["members"]:
                if m not in have:
                    target["members"].append((m, inf))
                elif not inf:
                    target["members"] = [(x, False if x == m else i) for x, i in target["members"]]
            target["owners"] += entry["owners"]
            target["single"] = target["single"] and entry["single"]
        for entry in merged:
            kind, members = entry["kind"], entry["members"]
            source = elements.add_requirement_group(members, owner_kind=kind)
            for owner in entry["owners"]:
                elements.add_edge(source, owner, kind)
            children = []
            for member, inferred in _shown(members):
                if inferred:
                    continue  # an inferred alternative is shown, but its own prerequisites are not followed
                instance = elements.member_id(members, member)
                if instance not in elements.expanded:
                    elements.expanded.add(instance)
                    children.append((member, instance))
            if children:
                self._walk_level(elements, children, path | {m for m, _ in children})

    def _walk_unlocks(self, elements, subject, subject_id, depth, offset, page_size=UNLOCK_PAGE_SIZE):
        entries = [e for e in self.unlocks(subject)
                   if e[0] not in elements.prereq_courses and e[0] != subject]
        page = entries[offset:offset + page_size]
        remaining = len(entries) - offset - len(page)
        elements.set_more(subject_id, remaining, offset + len(page))
        for requirer, kind, members in page:
            elements.add_course(requirer, role="unlock")
            alternatives = self._live_if_any([(m, inf) for m, inf in members if m != subject])
            alternatives = [(m, inf) for m, inf in alternatives if not self._is_retired(m)]
            if alternatives and page_size == UNLOCK_PAGE_SIZE:  # keep nested levels readable
                alt_id = elements.add_alternative_group(subject, alternatives)
                elements.add_edge(alt_id, requirer, kind, inferred=True)
            elements.add_edge(subject_id, requirer, kind)
            if depth > 1 and requirer not in elements.unlock_expanded:
                elements.unlock_expanded.add(requirer)
                self._walk_unlocks(elements, requirer, requirer, depth - 1, 0, NESTED_UNLOCK_PAGE_SIZE)
            elif depth <= 1:
                further = [e for e in self.unlocks(requirer)
                           if e[0] not in elements.prereq_courses and e[0] != requirer]
                elements.set_more(requirer, len(further), 0)


class _Elements:
    def __init__(self, graph):
        self.graph = graph
        self.nodes = {}
        self.edges = {}
        self.courses = set()
        self.expanded = set()
        self.unlock_expanded = set()
        self.prereq_courses = set()
        self.updates = {}

    @staticmethod
    def member_id(members, course):
        if len(members) == 1:
            return course
        return f"{_group_id(members)}|{course}"

    def _course_data(self, course, node_id, role, inferred=False, parent=None):
        info = self.graph.names.get(course, {"name": "", "retired": True, "unknown": True})
        prefix = department_of(course)
        retired = bool(info.get("retired"))
        unknown = bool(info.get("unknown"))
        name = "Unknown course" if unknown else info.get("name", "")
        classes = [role]
        if retired:
            classes.append("retired")
        if inferred:
            classes.append("inferred")
        data = {"id": node_id, "course": course, "name": name, "label": f"{course}\n{_shorten(name)}",
                "department": prefix, "color": UNKNOWN_COLOR if retired else department_color(prefix),
                "retired": retired, "inferred": inferred, "more": 0, "offset": 0}
        if parent:
            data["parent"] = parent
        return {"data": data, "classes": " ".join(classes)}

    def add_course(self, course, role="prereq", node_id=None, inferred=False, parent=None):
        node_id = node_id or course
        if node_id not in self.nodes:
            self.nodes[node_id] = self._course_data(course, node_id, role, inferred, parent)
        self.courses.add(course)
        return node_id

    def add_requirement_group(self, members, owner_kind):
        if len(members) == 1:
            return self.add_course(members[0][0], role="prereq", inferred=members[0][1])
        group = _group_id(members)
        if group not in self.nodes:
            self.nodes[group] = {"data": {"id": group, "label": "pick one", "kind": owner_kind},
                                 "classes": "group"}
            self._add_members(group, members, "prereq")
        return group

    def add_alternative_group(self, subject, alternatives):
        group = f"alt:{subject}:{_group_id(alternatives)}"
        if group not in self.nodes:
            self.nodes[group] = {"data": {"id": group, "label": f"or instead of {subject}"},
                                 "classes": "group alt"}
            self._add_members(group, alternatives, "alternative")
        return group

    def _add_members(self, group, members, role):
        for member, inferred in _shown(members):
            self.add_course(member, role=role, node_id=f"{group}|{member}", inferred=inferred, parent=group)
        hidden = _hidden(members)
        if hidden:
            hidden_nodes = [self._course_data(m, f"{group}|{m}", role, inf, group) for m, inf in hidden]
            self.nodes[f"{group}|more"] = {
                "data": {"id": f"{group}|more", "parent": group, "label": f"+{len(hidden)} more",
                         "name": f"{len(hidden)} more alternatives", "hidden": hidden_nodes},
                "classes": "more-members"}

    def add_edge(self, source, target, kind, inferred=False):
        edge_id = f"{source}>{target}"
        if edge_id not in self.edges:
            classes = kind + (" inferred" if inferred else "")
            self.edges[edge_id] = {"data": {"id": edge_id, "source": source, "target": target, "kind": kind},
                                   "classes": classes}

    def set_more(self, node_id, remaining, offset):
        node = self.nodes.get(node_id)
        if node:
            node["data"]["more"] = max(remaining, 0)
            node["data"]["offset"] = offset
        self.updates[node_id] = {"more": max(remaining, 0), "offset": offset}

    def result(self):
        if not self.edges:
            return _empty()
        departments = {n["data"]["department"] for n in self.nodes.values() if n["data"].get("department")}
        for n in self.nodes.values():
            departments.update(h["data"]["department"] for h in n["data"].get("hidden", []))
        prefixes = sorted(departments)
        legend = [{"department": p, "color": department_color(p),
                   "name": self.graph.departments.get(p, "")} for p in prefixes]
        return {"empty": False, "nodes": list(self.nodes.values()), "edges": list(self.edges.values()),
                "legend": legend, "updates": self.updates}


def _empty():
    return {"empty": True, "nodes": [], "edges": [], "legend": [], "updates": {}}


def _group_id(members):
    return "g:" + "-".join(sorted(m for m, _ in members))


def _ordered(members):
    """Stated alternatives first, inferred ones after, each sorted by course number."""
    return sorted(members, key=lambda m: (m[1], m[0]))


def _shown(members):
    return _ordered(members)[:MAX_GROUP_MEMBERS]


def _hidden(members):
    return _ordered(members)[MAX_GROUP_MEMBERS:]


def _shorten(name, limit=30):
    return name if len(name) <= limit else name[:limit - 1].rstrip() + "…"
