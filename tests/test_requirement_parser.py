import pytest

from website.requirement_parser import parse_requirements


def clauses(text):
    return parse_requirements(text).clauses


@pytest.mark.parametrize("text, expected", [
    ("", []),
    ("No course numbers here", []),
    ("01001", [("01001",)]),
    ("01001 and 01002", [("01001",), ("01002",)]),
    ("01001, 01002", [("01001",), ("01002",)]),
    ("01001 or 01002", [("01001", "01002")]),
    ("01001/01002/01003", [("01001", "01002", "01003")]),
    ("01001 eller 01002", [("01001", "01002")]),
    ("41501.41650", [("41501", "41650")]),  # DTU writes alternatives as a dotted list
    ("01001 or 01002 and 02002", [("01001", "01002"), ("02002",)]),  # OR binds tighter than AND
    ("(01001/01002) and (02001/02002)", [("01001", "01002"), ("02001", "02002")]),
    ("(01001/01002)(02001/02002)", [("01001", "01002"), ("02001", "02002")]),
    ("one of 01001, 01002 or 01003", [("01001", "01002", "01003")]),
    ("at least one of 01001 and 01002", [("01001", "01002")]),
    ("all of 01001/01002", [("01001",), ("01002",)]),
    ("01001. Knowledge of 02001", [("01001",), ("02001",)]),
    ("01001 and 01001/01002", [("01001",), ("01001", "01002")]),
    ("01001/\xad01002", [("01001", "01002")]),  # soft hyphens occur in the scraped text
    ("(01001/01002", [("01001", "01002")]),  # unbalanced parentheses are tolerated
    ("01001/01002)", [("01001", "01002")]),
    ("and 01001 or", [("01001",)]),  # dangling connectors are ignored
    ("010011 and 0100", []),  # not 5-digit course numbers
    ("(01001 and 01002) or 01003", [("01001", "01002", "01003")]),
])
def test_clauses(text, expected):
    assert clauses(text) == expected


@pytest.mark.parametrize("text, expected_clauses, expected_skipped", [
    ("not 02101 and 01001", [("01001",)], ["02101"]),
    ("01001 instead of 02105", [("01001",)], ["02105"]),
    ("Replaces 01005. Requires 01001", [("01001",)], ["01005"]),
    ("uden 02101", [], ["02101"]),
])
def test_numbers_after_negation_cues_are_skipped(text, expected_clauses, expected_skipped):
    result = parse_requirements(text)
    assert result.clauses == expected_clauses
    assert result.skipped == expected_skipped


def test_ambiguity_is_reported():
    assert parse_requirements("(01001 and 01002) or 01003").ambiguous
    assert parse_requirements("Knowledge of 01001 plus some 01002").ambiguous
    assert not parse_requirements("01001/01002 and 01003").ambiguous


# Real prerequisite texts from the 2026-2027 scrape
@pytest.mark.parametrize("text, expected", [
    ("27800/27802/27803/27804/27805 , Completion of either 27800,  27802, 27803, 27804, or 27805 "
     "(PhD Introductory Course) is an advantage",
     [("27800", "27802", "27803", "27804", "27805")]),
    ("11561/11562/12603/12604 , (11561/12604) Construction  Materials - use and testing, "
     "(11562/12603) Materials Science for  Civil Engineers",
     [("11561", "11562", "12603", "12604"), ("11561", "12604"), ("11562", "12603")]),
    ("02450/02502 , It is an advantage with  experience in machine learning and image analysis",
     [("02450", "02502")]),
    ("27022.27026.27051 , Ideally you have hands-on  experience from experimental molecular biological work",
     [("27022", "27026", "27051")]),
    ("25106 / 25313 / 25315 or equivalent", [("25106", "25313", "25315")]),
    ("(01911.01922)(01901/\xad01910).01920)/\xad01003/\xad",
     [("01911", "01922"), ("01901", "01910", "01920", "01003")]),
    ("22111.\xad22116.\xad22166.\xad22118.\xad22168.\xad , or equivalent. Able to solve bioinformatic problems",
     [("22111", "22116", "22166", "22118", "22168")]),
])
def test_real_texts(text, expected):
    assert clauses(text) == expected
