import pytest

from devops_assistant.analyze import analyze_log


@pytest.mark.parametrize("provider", ["github-actions", "gitlab-ci"])
def test_maven_execution_errors_take_precedence_over_build_failure(provider):
    log = "[ERROR] Tests run: 24, Failures: 0, Errors: 10, Skipped: 1\n[INFO] BUILD FAILURE"
    assert analyze_log(log, provider)["primary"] == "test"


def test_clean_maven_summary_does_not_attribute_later_build_failure_to_tests():
    log = "[INFO] Tests run: 24, Failures: 0, Errors: 0, Skipped: 1\n[INFO] BUILD FAILURE"
    assert analyze_log(log)["primary"] == "build"
