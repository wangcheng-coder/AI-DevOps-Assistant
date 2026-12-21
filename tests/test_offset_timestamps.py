from devops_assistant.analyze import repeated_error_lines


def test_rfc3339_offsets_are_metadata_not_distinct_errors():
    lines = [
        "2026-01-04T18:30:00+08:00 ERROR: widget missing",
        "2026-01-04T07:30:01.125-03:00 ERROR: widget missing",
        "2026-01-04T10:30:02Z ERROR: widget missing",
    ]
    assert repeated_error_lines("\n".join(lines)) == [{"line": "ERROR: widget missing", "count": 3}]


def test_datetime_inside_message_stays_in_the_error_key():
    assert not repeated_error_lines("ERROR: date 2026-01-04T18:30:00+08:00\nERROR: date 2026-01-04T18:30:01+08:00")
