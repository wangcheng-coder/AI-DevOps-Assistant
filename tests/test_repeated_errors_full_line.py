from devops_assistant.analyze import repeated_error_lines


def test_shared_preview_does_not_turn_different_failures_into_repeats():
    prefix = "ERROR: " + "component " * 30
    assert repeated_error_lines(prefix + "first\n" + prefix + "second") == []
    found = repeated_error_lines("\n".join([prefix + "first", prefix + "second", prefix + "first"]))
    assert len(found) == 1 and found[0]["count"] == 2
    assert len(found[0]["line"]) == 240


def test_top_repeats_remain_stable_across_frequency_ties():
    sample = ["ERROR: z", "ERROR: b", "ERROR: a", "error: a", "error: b", "error: z", "error: b"]
    assert repeated_error_lines("\n".join(sample), limit=2) == [
        {"line": "ERROR: b", "count": 3}, {"line": "ERROR: z", "count": 2}
    ]
