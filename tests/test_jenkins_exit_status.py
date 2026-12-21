from devops_assistant.analyze import analyze_log


def test_jenkins_success_does_not_mask_later_failure():
    log = "[Pipeline] { (Prepare)\nscript returned exit code 0\n[Pipeline] { (Test)\nscript returned exit code 12"
    assert analyze_log(log, provider="jenkins")["failed_stage"] == "Test"


def test_jenkins_success_is_not_a_failed_stage():
    assert analyze_log("[Pipeline] { (Prepare)\nscript returned exit code 0", provider="jenkins")["failed_stage"] is None
