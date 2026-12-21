from devops_assistant.analyze import analyze_log


def test_disk_full_after_long_prefix_has_bounded_matching_evidence():
    prefix = "uploading chunk " * 30
    signal = "no space left on device"
    result = analyze_log(prefix + signal)["disk_signals"]
    assert result["disk_full"] is True
    assert len(result["evidence"]) == 1
    assert signal in result["evidence"][0]
    assert len(result["evidence"][0]) <= 240
