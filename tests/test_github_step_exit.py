from devops_assistant.analyze import analyze_log


def test_successful_step_does_not_hide_later_failure():
    report = analyze_log("""##[group]Run format
Process completed with exit code 0.
##[endgroup]
##[group]Run verify
Process completed with exit code 12.
""")
    assert report["failed_stage"] == "verify"
    assert report["commands_executed"] is False


def test_zero_exit_without_failure_has_no_failed_stage():
    assert analyze_log("##[group]Run verify\nProcess completed with exit code 0.")["failed_stage"] is None
