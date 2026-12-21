from devops_assistant.analyze import correlate


def test_duplicate_input_is_not_a_cross_run_pattern():
    report = {"id": "first", "primary": "build", "tests": ["unit", "unit"], "fingerprint": "shared"}
    assert correlate([report, report]) == []


def test_repeated_evidence_preserves_order_of_distinct_run_ids():
    one = {"id": "a", "primary": "test", "tests": ["unit", "unit"], "fingerprint": "same"}
    two = dict(one, id="b")
    groups = correlate([two, one, two])
    assert len(groups) == 2
    assert all(group["ids"] == ["b", "a"] for group in groups)