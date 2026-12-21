from devops_assistant.analyze import analyze_log


def test_rate_limit_marker_after_long_prefix_is_counted_with_visible_evidence():
    signal = "HTTP 429"
    log = ("publishing chunk " * 25) + signal
    clusters = analyze_log(log + "\n" + log)["rate_limit_clusters"]
    assert len(clusters) == 1
    assert (clusters[0]["keyword"], clusters[0]["count"]) == ("429", 2)
    evidence, = clusters[0]["samples"]
    assert signal in evidence and len(evidence) <= 240