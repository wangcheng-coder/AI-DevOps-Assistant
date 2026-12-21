from devops_assistant.analyze import analyze_log


def test_raw_group_commands_track_nested_step_and_return_to_parent():
    prefix = "::group::Compile\n::group::Unit tests\n"
    error = "::error::Build failed"
    assert analyze_log(prefix + error)["failed_stage"] == "Unit tests"
    assert analyze_log(prefix + "::endgroup::\n" + error)["failed_stage"] == "Compile"


def test_group_command_quoted_in_log_is_not_a_new_step():
    log = "::group::Package\nShow the string ::group::Docs\n::error::Build failed"
    assert analyze_log(log)["failed_stage"] == "Package"
