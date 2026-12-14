import subprocess

from fastapi.testclient import TestClient

from devops_assistant.analyze import (
    analyze_log,
    connection_refused_clusters,
    disk_signals,
    dns_clusters,
    permission_signals,
    kafka_lag_clusters,
    redis_oom_signals,
    elasticsearch_circuit_signals,
    grpc_unavailable_signals,
    docker_oom_signals,
    panic_signals,
    npm_peer_clusters,
    pip_conflict_clusters,
    segfault_signals,
    flaky_clusters,
    rate_limit_clusters,
    repeated_error_lines,
    runtime_signals,
    tls_signals,
)
from devops_assistant.api import create_app

LOG = """
##[group]Run pytest
FAILED tests/test_order.py::test_total - AssertionError: expected 3
src/order/service.py:42: in total
E   AssertionError
password=super-secret token: ghp_abcdefghijklmnopqrstuvwxyz123456
rm -rf /
There were test failures
"""


def test_log_is_redacted_and_commands_are_not_run(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    report = analyze_log(LOG)
    assert report["primary"] == "test"
    assert report["certainty"] == "pattern"
    assert report["commands_executed"] is False
    assert "super-secret" not in report["redacted_log"]
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in report["redacted_log"]
    assert report["files"][0] == {"path": "src/order/service.py", "line": 42}
    assert "tests/test_order.py::test_total" in report["tests"]
    assert any(item.startswith("rm -rf") for item in report["untrusted_commands"])
    assert report["failed_stage"] == "pytest"


def test_gitlab_job_log_is_classified_without_running_commands():
    report = analyze_log(
        "Running with gitlab-runner 16.0\nERROR: Job failed: exit status 1\nglpat-abcdefghijklmnopqrst\n",
        "gitlab-ci",
    )
    assert report["provider"] == "gitlab-ci"
    assert report["primary"] == "job-failed"
    assert report["commands_executed"] is False
    assert "glpat-abcdefghijklmnopqrst" not in report["redacted_log"]


def test_python_traceback_file_is_recorded():
    report = analyze_log('Traceback (most recent call last):\n  File "src/order/service.py", line 42, in total\nAssertionError\n')
    assert {"path": "src/order/service.py", "line": 42} in report["files"]


def test_jenkins_stays_unsupported():
    report = analyze_log("Build step 'Execute shell' marked build as failure", "jenkins")
    assert report["primary"] == "unsupported"
    assert report["failed_stage"] is None


def test_failure_stage_names_the_step_and_does_not_run_commands():
    after_group = analyze_log(
        "##[group]Run actions/checkout@v4\n##[endgroup]\n"
        "##[group]Run npm test\n##[endgroup]\n"
        "##[error]Process completed with exit code 1.\n"
    )
    assert after_group["failed_stage"] == "npm test"
    assert after_group["primary"] == "ci-error"
    assert after_group["commands_executed"] is False
    jenkins = """
[Pipeline] { (Build)
[Pipeline] { (Test)
Stage "Deploy" skipped due to earlier failure
Build step 'Execute shell' marked build as failure
Finished: FAILURE
"""
    report = analyze_log(jenkins, "jenkins")
    assert report["primary"] == "unsupported"
    assert report["failed_stage"] == "Test"
    assert report["commands_executed"] is False
    assert report["suggestions"] == ["不要猜测根因。补充失败步骤的原始日志后再分析。"]


def test_repeated_error_lines_are_counted_without_running_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
2024-06-01T00:00:00Z ERROR: connection reset by peer
2024-06-01T00:00:01Z ERROR: connection reset by peer
error: connection reset by peer
java.lang.OutOfMemoryError: Java heap space
java.lang.OutOfMemoryError: Java heap space
ERROR: token ghp_abcdefghijklmnopqrstuvwxyz123456
ERROR: token ghp_abcdefghijklmnopqrstuvwxyz123456
password=super-secret
password=super-secret
Running step
Running step
rm -rf /
rm -rf /
ERROR: only once
"""
    report = analyze_log(log)
    assert report["commands_executed"] is False
    assert report["repeated_errors"][0] == {"line": "ERROR: connection reset by peer", "count": 3}
    assert report["repeated_errors"][1] == {
        "line": "java.lang.OutOfMemoryError: Java heap space",
        "count": 2,
    }
    assert report["repeated_errors"][2] == {"line": "ERROR: token [REDACTED_TOKEN]", "count": 2}
    blob = "\n".join(item["line"] for item in report["repeated_errors"])
    assert "super-secret" not in blob
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "rm -rf" not in blob
    assert "only once" not in blob
    assert "Running step" not in blob
    assert analyze_log(log, error_limit=1)["repeated_errors"] == [report["repeated_errors"][0]]
    assert repeated_error_lines(log, limit=0) == []
    jenkins = analyze_log("ERROR: boom\nERROR: boom\n", "jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["commands_executed"] is False
    assert jenkins["repeated_errors"] == [{"line": "ERROR: boom", "count": 2}]


def test_api_returns_repeated_errors(tmp_path):
    client = TestClient(create_app(str(tmp_path / "repeated.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "ERROR: boom\nERROR: boom\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["repeated_errors"] == [{"line": "ERROR: boom", "count": 2}]


def test_runtime_signals_detect_oom_and_exit_codes_without_running_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    oom = analyze_log(
        "java.lang.OutOfMemoryError: Java heap space token: ghp_abcdefghijklmnopqrstuvwxyz123456\n"
        "rm -rf /\n"
    )
    assert oom["primary"] == "unknown"
    assert oom["commands_executed"] is False
    assert oom["runtime_signals"]["oom"] is True
    assert oom["runtime_signals"]["nonzero_exit"] is False
    assert oom["runtime_signals"]["exit_codes"] == []
    evidence = "\n".join(oom["runtime_signals"]["oom_evidence"])
    assert "Java heap space" in evidence
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in evidence
    assert "rm -rf" not in evidence

    killed = analyze_log("##[error]Process completed with exit code 137.\n")
    assert killed["primary"] == "ci-error"
    assert killed["commands_executed"] is False
    assert killed["runtime_signals"]["oom"] is True
    assert killed["runtime_signals"]["exit_codes"] == [137]
    assert killed["runtime_signals"]["nonzero_exit"] is True

    codes = runtime_signals(
        "script returned exit code 2\nERROR: Job failed: exit status 1\nexit code 2\nall good, exit code 0\n"
    )
    assert codes == {
        "oom": False,
        "oom_evidence": [],
        "exit_codes": [2, 1, 0],
        "nonzero_exit": True,
    }
    quiet = analyze_log("all checks completed\nno error marker")
    assert quiet["runtime_signals"]["oom"] is False
    assert quiet["runtime_signals"]["exit_codes"] == []
    jenkins = analyze_log("Killed process 12 (java) total-vm:1kB\nexit code 137\n", "jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["commands_executed"] is False
    assert jenkins["runtime_signals"]["oom"] is True
    assert jenkins["runtime_signals"]["exit_codes"] == [137]


def test_api_returns_runtime_signals(tmp_path):
    client = TestClient(create_app(str(tmp_path / "signals.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "Cannot allocate memory\nProcess completed with exit code 1.\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    signals = created.json()["report"]["runtime_signals"]
    assert signals["oom"] is True
    assert signals["exit_codes"] == [1]
    assert signals["nonzero_exit"] is True
    assert "Cannot allocate memory" in signals["oom_evidence"][0]


def test_flaky_keyword_clusters_do_not_change_category_or_run_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
Flaky test tests/test_order.py::test_total
flaky test tests/test_order.py::test_total
intermittent failure while flaky
passed on retry
passed on retry
ERROR: token ghp_abcdefghijklmnopqrstuvwxyz123456 flaky
rm -rf /
retry the deployment
rerun the job
"""
    report = analyze_log(log)
    assert report["primary"] == "unknown"
    assert report["commands_executed"] is False
    assert report["runtime_signals"]["oom"] is False
    assert report["runtime_signals"]["exit_codes"] == []
    clusters = {item["keyword"]: item for item in report["flaky_clusters"]}
    assert list(clusters) == ["flaky", "retry"]
    assert clusters["flaky"]["count"] == 4
    assert clusters["flaky"]["samples"][0] == "Flaky test tests/test_order.py::test_total"
    assert any("intermittent" in line for line in clusters["flaky"]["samples"])
    assert clusters["retry"] == {"keyword": "retry", "count": 2, "samples": ["passed on retry"]}
    blob = "\n".join(line for item in report["flaky_clusters"] for line in item["samples"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "[REDACTED_TOKEN]" in blob
    assert "rm -rf" not in blob
    assert "deployment" not in blob
    bare = flaky_clusters("retry the deployment\nrerun the job\nre-run failed tests\n")
    assert bare == [{"keyword": "retry", "count": 1, "samples": ["re-run failed tests"]}]
    jenkins = analyze_log("Flaky test FooTest.bar\n", "jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["commands_executed"] is False
    assert jenkins["flaky_clusters"] == [{"keyword": "flaky", "count": 1, "samples": ["Flaky test FooTest.bar"]}]
    quiet = analyze_log("all checks completed\nno error marker")
    assert quiet["flaky_clusters"] == []
    assert quiet["primary"] == "unknown"


def test_api_returns_flaky_clusters(tmp_path):
    client = TestClient(create_app(str(tmp_path / "flaky.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "passed after retry\npassed after retry\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["flaky_clusters"] == [
        {"keyword": "retry", "count": 2, "samples": ["passed after retry"]}
    ]


def test_tls_signals_detect_certificate_errors_without_running_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
ERROR: token ghp_abcdefghijklmnopqrstuvwxyz123456 certificate verify failed
certificate verify failed: self signed certificate
rm -rf /
tls handshake failure while calling the registry
"""
    report = analyze_log(log)
    assert report["primary"] == "unknown"
    assert report["commands_executed"] is False
    assert report["flaky_clusters"] == []
    assert report["tls_signals"]["tls"] is True
    assert report["tls_signals"]["evidence"][0] == "ERROR: token [REDACTED_TOKEN] certificate verify failed"
    blob = "\n".join(report["tls_signals"]["evidence"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "[REDACTED_TOKEN]" in blob
    assert "rm -rf" not in blob
    bare = tls_signals("PKIX path building failed\ncertificate has expired\n")
    assert bare["tls"] is True
    assert bare["evidence"][0] == "PKIX path building failed"
    jenkins = analyze_log("x509: certificate has expired or is not yet valid\n", "jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["commands_executed"] is False
    assert jenkins["tls_signals"]["tls"] is True
    quiet = analyze_log("all checks completed\nno error marker")
    assert quiet["tls_signals"] == {"tls": False, "evidence": []}
    assert quiet["primary"] == "unknown"
    plain = tls_signals("unknown category in the report\n")
    assert plain["tls"] is False


def test_api_returns_tls_signals(tmp_path):
    client = TestClient(create_app(str(tmp_path / "tls.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "unable to get local issuer certificate\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["tls_signals"]["tls"] is True
    assert "unable to get local issuer certificate" in created.json()["report"]["tls_signals"]["evidence"][0]


def test_disk_signals_detect_full_disk_without_running_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
ERROR: token ghp_abcdefghijklmnopqrstuvwxyz123456 No space left on device
OSError: [Errno 28] No space left on device
rm -rf /
disk is full while writing the cache
"""
    report = analyze_log(log)
    assert report["primary"] == "unknown"
    assert report["commands_executed"] is False
    assert report["tls_signals"]["tls"] is False
    assert report["disk_signals"]["disk_full"] is True
    assert report["disk_signals"]["evidence"][0] == "ERROR: token [REDACTED_TOKEN] No space left on device"
    blob = "\n".join(report["disk_signals"]["evidence"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "rm -rf" not in blob
    bare = disk_signals("java.io.IOException: No space left on device\nENOSPC\n")
    assert bare["disk_full"] is True
    assert "ENOSPC" in bare["evidence"]
    jenkins = analyze_log("Not enough space on the disk\n", "jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["commands_executed"] is False
    assert jenkins["disk_signals"]["disk_full"] is True
    quiet = analyze_log("all checks completed\nno error marker")
    assert quiet["disk_signals"] == {"disk_full": False, "evidence": []}
    assert disk_signals("the report is full of warnings\n")["disk_full"] is False


def test_api_returns_disk_signals(tmp_path):
    client = TestClient(create_app(str(tmp_path / "disk.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "write failed: disk full\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["disk_signals"]["disk_full"] is True
    assert "disk full" in created.json()["report"]["disk_signals"]["evidence"][0]


def test_rate_limit_clusters_do_not_change_category_or_run_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
HTTP 429 Too Many Requests
HTTP 429 Too Many Requests
ERROR: token ghp_abcdefghijklmnopqrstuvwxyz123456 status 429
rm -rf /
rate limit exceeded
Retry-After: 30
retry the deployment
"""
    report = analyze_log(log)
    assert report["primary"] == "unknown"
    assert report["commands_executed"] is False
    assert report["flaky_clusters"] == []
    assert report["disk_signals"]["disk_full"] is False
    clusters = {item["keyword"]: item for item in report["rate_limit_clusters"]}
    assert list(clusters) == ["429", "rate-limit"]
    assert clusters["429"]["count"] == 3
    assert clusters["429"]["samples"][0] == "HTTP 429 Too Many Requests"
    blob = "\n".join(line for item in report["rate_limit_clusters"] for line in item["samples"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "[REDACTED_TOKEN]" in blob
    assert "rm -rf" not in blob
    assert "deployment" not in blob
    bare = rate_limit_clusters("port 4290 is open\nretry the deployment\nAPI rate-limit exceeded\n")
    assert bare == [{"keyword": "rate-limit", "count": 1, "samples": ["API rate-limit exceeded"]}]
    mixed = analyze_log("FAILED tests/test_order.py::test_total\nHTTP 429 Too Many Requests\n")
    assert mixed["primary"] == "test"
    assert mixed["commands_executed"] is False
    assert mixed["rate_limit_clusters"] == [
        {"keyword": "429", "count": 1, "samples": ["HTTP 429 Too Many Requests"]}
    ]
    jenkins = analyze_log("Too Many Requests\n", "jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["commands_executed"] is False
    assert jenkins["rate_limit_clusters"] == [
        {"keyword": "rate-limit", "count": 1, "samples": ["Too Many Requests"]}
    ]
    quiet = analyze_log("all checks completed\nno error marker")
    assert quiet["rate_limit_clusters"] == []
    assert quiet["primary"] == "unknown"


def test_api_returns_rate_limit_clusters(tmp_path):
    client = TestClient(create_app(str(tmp_path / "rate.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "status code 429\nstatus code 429\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["rate_limit_clusters"] == [
        {"keyword": "429", "count": 2, "samples": ["status code 429"]}
    ]


def test_connection_refused_clusters_do_not_change_category_or_run_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
dial tcp 10.0.0.8:443: connect: connection refused
dial tcp 10.0.0.8:443: connect: connection refused
ERROR: token ghp_abcdefghijklmnopqrstuvwxyz123456 connection refused
rm -rf /
connect ECONNREFUSED 127.0.0.1:5432
java.net.ConnectException: ConnectionRefusedError
No connection could be made because the target machine actively refused it
Could not resolve host example.invalid
Permission denied
"""
    report = analyze_log(log)
    assert report["primary"] == "network"
    assert report["commands_executed"] is False
    assert report["rate_limit_clusters"] == []
    clusters = {item["keyword"]: item for item in report["connection_refused_clusters"]}
    assert list(clusters) == ["ECONNREFUSED", "connection-refused"]
    assert clusters["ECONNREFUSED"]["count"] == 1
    assert clusters["connection-refused"]["count"] == 5
    assert clusters["connection-refused"]["samples"][0] == "dial tcp 10.0.0.8:443: connect: connection refused"
    blob = "\n".join(line for item in report["connection_refused_clusters"] for line in item["samples"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "[REDACTED_TOKEN]" in blob
    assert "rm -rf" not in blob
    assert "resolve host" not in blob
    assert "Permission denied" not in blob
    bare = connection_refused_clusters(
        "connection reset by peer\nrefused to merge\nCould not resolve host example.invalid\n"
        "Error: connect ECONNREFUSED 127.0.0.1:9 (connection refused)\n"
    )
    assert bare == [{"keyword": "ECONNREFUSED", "count": 1, "samples": ["Error: connect ECONNREFUSED 127.0.0.1:9 (connection refused)"]}]
    mixed = analyze_log("FAILED tests/test_order.py::test_total\nconnection refused\n")
    assert mixed["primary"] == "test"
    assert mixed["commands_executed"] is False
    assert mixed["connection_refused_clusters"] == [
        {"keyword": "connection-refused", "count": 1, "samples": ["connection refused"]}
    ]
    jenkins = analyze_log("actively refused\n", "jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["commands_executed"] is False
    assert jenkins["connection_refused_clusters"] == [
        {"keyword": "connection-refused", "count": 1, "samples": ["actively refused"]}
    ]
    quiet = analyze_log("all checks completed\nno error marker")
    assert quiet["connection_refused_clusters"] == []
    assert quiet["primary"] == "unknown"


def test_api_returns_connection_refused_clusters(tmp_path):
    client = TestClient(create_app(str(tmp_path / "refused.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "connection refused\nconnection refused\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["connection_refused_clusters"] == [
        {"keyword": "connection-refused", "count": 2, "samples": ["connection refused"]}
    ]


def test_dns_clusters_do_not_change_category_or_run_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
Could not resolve host example.invalid
Could not resolve host example.invalid
ERROR: token ghp_abcdefghijklmnopqrstuvwxyz123456 getaddrinfo failed
rm -rf /
curl: (6) Could not resolve host: example.invalid
Temporary failure in name resolution
dial tcp: lookup example.invalid: no such host
Error: getaddrinfo ENOTFOUND example.invalid
java.net.UnknownHostException: example.invalid
connection refused
"""
    report = analyze_log(log)
    assert report["primary"] == "network"
    assert report["commands_executed"] is False
    assert report["connection_refused_clusters"] == [
        {"keyword": "connection-refused", "count": 1, "samples": ["connection refused"]}
    ]
    clusters = {item["keyword"]: item for item in report["dns_clusters"]}
    assert list(clusters) == ["ENOTFOUND", "name-resolution"]
    assert clusters["ENOTFOUND"]["count"] == 1
    assert clusters["name-resolution"]["count"] == 7
    assert clusters["name-resolution"]["samples"][0] == "Could not resolve host example.invalid"
    blob = "\n".join(line for item in report["dns_clusters"] for line in item["samples"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "[REDACTED_TOKEN]" in blob
    assert "rm -rf" not in blob
    assert "connection refused" not in blob
    bare = dns_clusters(
        "host is healthy\nresolved the ticket\nName or service not known\n"
        "Error: getaddrinfo ENOTFOUND example.invalid\n"
    )
    assert bare == [
        {"keyword": "ENOTFOUND", "count": 1, "samples": ["Error: getaddrinfo ENOTFOUND example.invalid"]},
        {"keyword": "name-resolution", "count": 1, "samples": ["Name or service not known"]},
    ]
    mixed = analyze_log("FAILED tests/test_order.py::test_total\nCould not resolve host example.invalid\n")
    assert mixed["primary"] == "test"
    assert mixed["commands_executed"] is False
    assert mixed["dns_clusters"] == [
        {"keyword": "name-resolution", "count": 1, "samples": ["Could not resolve host example.invalid"]}
    ]
    jenkins = analyze_log("NXDOMAIN\n", "jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["commands_executed"] is False
    assert jenkins["dns_clusters"] == [{"keyword": "name-resolution", "count": 1, "samples": ["NXDOMAIN"]}]
    quiet = analyze_log("all checks completed\nno error marker")
    assert quiet["dns_clusters"] == []
    assert quiet["primary"] == "unknown"


def test_api_returns_dns_clusters(tmp_path):
    client = TestClient(create_app(str(tmp_path / "dns.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "NXDOMAIN\nNXDOMAIN\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["dns_clusters"] == [
        {"keyword": "name-resolution", "count": 2, "samples": ["NXDOMAIN"]}
    ]


def test_permission_signals_do_not_change_category_or_run_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
Permission denied
Permission denied
ERROR: token ghp_abcdefghijklmnopqrstuvwxyz123456 open /tmp/out: permission denied
rm -rf /
EACCES: permission denied, mkdir '/opt/data'
Access is denied
operation not permitted
sudo: a password is required
connect ECONNREFUSED 127.0.0.1:5432
"""
    report = analyze_log(log)
    assert report["primary"] == "network"
    assert report["commands_executed"] is False
    assert report["dns_clusters"] == []
    assert report["permission_signals"]["permission_denied"] is True
    assert report["permission_signals"]["evidence"][0] == "Permission denied"
    assert len(report["permission_signals"]["evidence"]) == 3
    blob = "\n".join(report["permission_signals"]["evidence"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "[REDACTED_TOKEN]" in blob
    assert "rm -rf" not in blob
    assert "ECONNREFUSED" not in blob
    bare = permission_signals("filesystem permissions look fine\nEPERM\n")
    assert bare["permission_denied"] is True
    assert bare["evidence"] == ["EPERM"]
    mixed = analyze_log("FAILED tests/test_order.py::test_total\nPermission denied\n")
    assert mixed["primary"] == "test"
    assert mixed["commands_executed"] is False
    assert mixed["permission_signals"]["permission_denied"] is True
    jenkins = analyze_log("Access is denied\n", "jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["commands_executed"] is False
    assert jenkins["permission_signals"]["permission_denied"] is True
    quiet = analyze_log("all checks completed\nno error marker")
    assert quiet["permission_signals"] == {"permission_denied": False, "evidence": []}
    assert quiet["primary"] == "unknown"


def test_api_returns_permission_signals(tmp_path):
    client = TestClient(create_app(str(tmp_path / "permission.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "Permission denied\nPermission denied\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["permission_signals"]["permission_denied"] is True
    assert created.json()["report"]["permission_signals"]["evidence"] == ["Permission denied"]


def test_segfault_signals_do_not_change_category_or_run_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
Segmentation fault
Segmentation fault
ERROR: token ghp_abcdefghijklmnopqrstuvwxyz123456 SIGSEGV
rm -rf /
segfault at 10 ip 0000000000400000
Process received SIGSEGV
SIGABRT
connect ECONNREFUSED 127.0.0.1:5432
"""
    report = analyze_log(log)
    assert report["primary"] == "network"
    assert report["commands_executed"] is False
    assert report["permission_signals"]["permission_denied"] is False
    assert report["segfault_signals"]["segfault"] is True
    assert report["segfault_signals"]["evidence"][0] == "Segmentation fault"
    assert len(report["segfault_signals"]["evidence"]) == 3
    blob = "\n".join(report["segfault_signals"]["evidence"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "[REDACTED_TOKEN]" in blob
    assert "rm -rf" not in blob
    assert "SIGABRT" not in blob
    assert "ECONNREFUSED" not in blob
    bare = segfault_signals("the segment is healthy\nSIGSEGV\n")
    assert bare == {"segfault": True, "evidence": ["SIGSEGV"]}
    mixed = analyze_log("FAILED tests/test_order.py::test_total\nsegmentation fault\n")
    assert mixed["primary"] == "test"
    assert mixed["commands_executed"] is False
    assert mixed["segfault_signals"]["segfault"] is True
    jenkins = analyze_log("segfault\n", "jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["commands_executed"] is False
    assert jenkins["segfault_signals"] == {"segfault": True, "evidence": ["segfault"]}
    quiet = analyze_log("all checks completed\nno error marker")
    assert quiet["segfault_signals"] == {"segfault": False, "evidence": []}
    assert quiet["primary"] == "unknown"


def test_api_returns_segfault_signals(tmp_path):
    client = TestClient(create_app(str(tmp_path / "segfault.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "SIGSEGV\nSIGSEGV\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["segfault_signals"] == {"segfault": True, "evidence": ["SIGSEGV"]}


def test_npm_peer_clusters_do_not_change_category_or_run_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
npm ERR! code ERESOLVE
npm ERR! code ERESOLVE
npm ERR! peer dep missing react@"^18"
ERROR: token ghp_abcdefghijklmnopqrstuvwxyz123456 npm ERR! ERESOLVE unable to resolve dependency tree
rm -rf /
peer dependency "webpack" not satisfied
npm ERR! 404 Not Found
Could not resolve dependencies
"""
    report = analyze_log(log)
    assert report["primary"] == "dependency"
    assert report["commands_executed"] is False
    assert report["segfault_signals"]["segfault"] is False
    clusters = {item["keyword"]: item for item in report["npm_peer_clusters"]}
    assert list(clusters) == ["ERESOLVE", "peer-dep"]
    assert clusters["ERESOLVE"]["count"] == 3
    assert clusters["peer-dep"]["count"] == 2
    assert clusters["ERESOLVE"]["samples"][0] == "npm ERR! code ERESOLVE"
    blob = "\n".join(line for item in report["npm_peer_clusters"] for line in item["samples"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "[REDACTED_TOKEN]" in blob
    assert "rm -rf" not in blob
    assert "404" not in blob
    assert "Could not resolve dependencies" not in blob
    bare = npm_peer_clusters("npm ERR! code E404\npeer review passed\nnpm ERR! code ERESOLVE\n")
    assert bare == [{"keyword": "ERESOLVE", "count": 1, "samples": ["npm ERR! code ERESOLVE"]}]
    mixed = analyze_log("FAILED tests/test_order.py::test_total\nnpm ERR! peer dep missing\n")
    assert mixed["primary"] == "test"
    assert mixed["commands_executed"] is False
    assert mixed["npm_peer_clusters"] == [
        {"keyword": "peer-dep", "count": 1, "samples": ["npm ERR! peer dep missing"]}
    ]
    jenkins = analyze_log("peer dependency missing\n", "jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["commands_executed"] is False
    assert jenkins["npm_peer_clusters"] == [
        {"keyword": "peer-dep", "count": 1, "samples": ["peer dependency missing"]}
    ]
    quiet = analyze_log("all checks completed\nno error marker")
    assert quiet["npm_peer_clusters"] == []
    assert quiet["primary"] == "unknown"


def test_pip_conflict_clusters_do_not_change_category_or_run_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
ResolutionImpossible: the user requested requests==1
ResolutionImpossible: the user requested requests==1
Could not find a version that satisfies the requirement bar
token ghp_abcdefghijklmnopqrstuvwxyz123456 ResolutionImpossible: locked
rm -rf /
npm ERR! code ERESOLVE
npm ERR! peer dep missing
"""
    report = analyze_log(log)
    assert report["primary"] == "unknown"
    assert report["commands_executed"] is False
    assert report["npm_peer_clusters"]
    clusters = {item["keyword"]: item for item in report["pip_conflict_clusters"]}
    assert list(clusters) == ["resolution-impossible", "no-matching-distribution"]
    assert clusters["resolution-impossible"]["count"] == 3
    assert clusters["no-matching-distribution"]["count"] == 1
    assert clusters["resolution-impossible"]["samples"][0] == "ResolutionImpossible: the user requested requests==1"
    blob = "\n".join(line for item in report["pip_conflict_clusters"] for line in item["samples"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "[REDACTED_TOKEN]" in blob
    assert "rm -rf" not in blob
    assert "ERESOLVE" not in blob
    assert "peer dep" not in blob
    npm_only = analyze_log("npm ERR! code ERESOLVE\n")
    assert npm_only["pip_conflict_clusters"] == []
    assert npm_only["npm_peer_clusters"]
    both = pip_conflict_clusters(
        "ResolutionImpossible because Could not find a version that satisfies the requirement foo"
    )
    assert both == [
        {
            "keyword": "resolution-impossible",
            "count": 1,
            "samples": ["ResolutionImpossible because Could not find a version that satisfies the requirement foo"],
        }
    ]
    quiet = analyze_log("all checks completed\nno marker")
    assert quiet["pip_conflict_clusters"] == []
    assert quiet["primary"] == "unknown"
    jenkins = analyze_log("Could not find a version that satisfies the requirement demo", provider="jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["commands_executed"] is False
    assert jenkins["pip_conflict_clusters"] == [
        {
            "keyword": "no-matching-distribution",
            "count": 1,
            "samples": ["Could not find a version that satisfies the requirement demo"],
        }
    ]


def test_api_returns_pip_conflict_clusters(tmp_path):
    client = TestClient(create_app(str(tmp_path / "pip.sqlite3")))
    created = client.post(
        "/api/diagnoses",
        json={"log": "ResolutionImpossible: the user requested requests==1\nResolutionImpossible: the user requested requests==1\n"},
    )
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["pip_conflict_clusters"] == [
        {
            "keyword": "resolution-impossible",
            "count": 2,
            "samples": ["ResolutionImpossible: the user requested requests==1"],
        }
    ]


def test_api_returns_npm_peer_clusters(tmp_path):
    client = TestClient(create_app(str(tmp_path / "npm.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "npm ERR! code ERESOLVE\nnpm ERR! code ERESOLVE\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["npm_peer_clusters"] == [
        {"keyword": "ERESOLVE", "count": 2, "samples": ["npm ERR! code ERESOLVE"]}
    ]


def test_kafka_lag_clusters_do_not_change_category_or_run_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
consumer lag is 5000
consumer lag is 5000
records-lag-max = 1200
ERROR: token ghp_abcdefghijklmnopqrstuvwxyz123456 consumer-lag group orders
rm -rf /
max lag 40
network lag is normal
connect ECONNREFUSED 127.0.0.1:9092
"""
    report = analyze_log(log)
    assert report["primary"] == "network"
    assert report["commands_executed"] is False
    assert report["npm_peer_clusters"] == []
    clusters = {item["keyword"]: item for item in report["kafka_lag_clusters"]}
    assert list(clusters) == ["consumer-lag", "records-lag"]
    assert clusters["consumer-lag"]["count"] == 3
    assert clusters["records-lag"]["count"] == 2
    assert clusters["consumer-lag"]["samples"][0] == "consumer lag is 5000"
    blob = "\n".join(line for item in report["kafka_lag_clusters"] for line in item["samples"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "[REDACTED_TOKEN]" in blob
    assert "rm -rf" not in blob
    assert "network lag" not in blob
    assert "ECONNREFUSED" not in blob
    bare = kafka_lag_clusters("lagging behind\nrecords lag = 3\n")
    assert bare == [{"keyword": "records-lag", "count": 1, "samples": ["records lag = 3"]}]
    mixed = analyze_log("FAILED tests/test_order.py::test_total\nconsumer lag is 1\n")
    assert mixed["primary"] == "test"
    assert mixed["commands_executed"] is False
    assert mixed["kafka_lag_clusters"] == [
        {"keyword": "consumer-lag", "count": 1, "samples": ["consumer lag is 1"]}
    ]
    jenkins = analyze_log("max-lag 9\n", "jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["commands_executed"] is False
    assert jenkins["kafka_lag_clusters"] == [{"keyword": "records-lag", "count": 1, "samples": ["max-lag 9"]}]
    quiet = analyze_log("all checks completed\nno error marker")
    assert quiet["kafka_lag_clusters"] == []
    assert quiet["primary"] == "unknown"


def test_redis_oom_signals_do_not_change_category_or_run_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
OOM command not allowed when used memory > 'maxmemory'
OOM command not allowed when used memory > 'maxmemory'
ERROR: token ghp_abcdefghijklmnopqrstuvwxyz123456 Redis is out of memory
rm -rf /
Java heap space
OutOfMemoryError
"""
    report = analyze_log(log)
    assert report["primary"] == "unknown"
    assert report["commands_executed"] is False
    assert report["runtime_signals"]["oom"] is True
    assert report["redis_oom_signals"]["redis_oom"] is True
    assert len(report["redis_oom_signals"]["evidence"]) == 2
    blob = "\n".join(report["redis_oom_signals"]["evidence"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "[REDACTED_TOKEN]" in blob
    assert "rm -rf" not in blob
    assert "Java heap space" not in blob
    assert "OutOfMemoryError" not in blob
    heap = analyze_log("java.lang.OutOfMemoryError: Java heap space\n")
    assert heap["redis_oom_signals"] == {"redis_oom": False, "evidence": []}
    assert heap["runtime_signals"]["oom"] is True
    quiet = redis_oom_signals("all checks completed")
    assert quiet == {"redis_oom": False, "evidence": []}
    jenkins = analyze_log("used memory > maxmemory", provider="jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["redis_oom_signals"]["redis_oom"] is True
    assert jenkins["commands_executed"] is False


def test_elasticsearch_circuit_signals_do_not_change_category_or_run_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
circuit_breaking_exception: [parent] Data too large
circuit_breaking_exception: [parent] Data too large
ERROR: token ghp_abcdefghijklmnopqrstuvwxyz123456 elasticsearch circuit breaker tripped
rm -rf /
Java heap space
OutOfMemoryError
"""
    report = analyze_log(log)
    assert report["primary"] == "unknown"
    assert report["commands_executed"] is False
    assert report["runtime_signals"]["oom"] is True
    assert report["elasticsearch_circuit_signals"]["elasticsearch_circuit"] is True
    assert len(report["elasticsearch_circuit_signals"]["evidence"]) == 2
    blob = "\n".join(report["elasticsearch_circuit_signals"]["evidence"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "[REDACTED_TOKEN]" in blob
    assert "rm -rf" not in blob
    assert "Java heap space" not in blob
    assert "OutOfMemoryError" not in blob
    heap = analyze_log("java.lang.OutOfMemoryError: Java heap space\n")
    assert heap["elasticsearch_circuit_signals"] == {"elasticsearch_circuit": False, "evidence": []}
    assert heap["runtime_signals"]["oom"] is True
    generic = elasticsearch_circuit_signals("circuit breaker open")
    assert generic == {"elasticsearch_circuit": False, "evidence": []}
    quiet = elasticsearch_circuit_signals("all checks completed")
    assert quiet == {"elasticsearch_circuit": False, "evidence": []}
    jenkins = analyze_log("[parent] Data too large", provider="jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["elasticsearch_circuit_signals"]["elasticsearch_circuit"] is True
    assert jenkins["commands_executed"] is False


def test_grpc_unavailable_signals_do_not_change_category_or_run_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
StatusCode.UNAVAILABLE
StatusCode.UNAVAILABLE
token ghp_abcdefghijklmnopqrstuvwxyz123456 grpc status UNAVAILABLE
rm -rf /
connection refused
Service Unavailable
"""
    report = analyze_log(log)
    assert report["primary"] == "unknown"
    assert report["commands_executed"] is False
    assert report["grpc_unavailable_signals"]["grpc_unavailable"] is True
    assert len(report["grpc_unavailable_signals"]["evidence"]) == 2
    blob = "\n".join(report["grpc_unavailable_signals"]["evidence"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "[REDACTED_TOKEN]" in blob
    assert "rm -rf" not in blob
    assert "connection refused" not in blob
    assert "Service Unavailable" not in blob
    refused = analyze_log("connection refused\n")
    assert refused["grpc_unavailable_signals"] == {"grpc_unavailable": False, "evidence": []}
    assert refused["connection_refused_clusters"]
    http = grpc_unavailable_signals("503 Service Unavailable")
    assert http == {"grpc_unavailable": False, "evidence": []}
    quiet = grpc_unavailable_signals("all checks completed")
    assert quiet == {"grpc_unavailable": False, "evidence": []}
    rpc = grpc_unavailable_signals("rpc error: code = Unavailable desc = upstream")
    assert rpc["grpc_unavailable"] is True
    assert rpc["evidence"] == ["rpc error: code = Unavailable desc = upstream"]
    jenkins = analyze_log("StatusCode.UNAVAILABLE", provider="jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["grpc_unavailable_signals"]["grpc_unavailable"] is True
    assert jenkins["commands_executed"] is False


def test_docker_oom_signals_do_not_change_category_or_run_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
State: OOMKilled
State: OOMKilled
token ghp_abcdefghijklmnopqrstuvwxyz123456 container reason OOMKilled
rm -rf /
Java heap space
used memory > maxmemory
"""
    report = analyze_log(log)
    assert report["primary"] == "unknown"
    assert report["commands_executed"] is False
    assert report["docker_oom_signals"]["docker_oom"] is True
    assert len(report["docker_oom_signals"]["evidence"]) == 2
    blob = "\n".join(report["docker_oom_signals"]["evidence"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "[REDACTED_TOKEN]" in blob
    assert "rm -rf" not in blob
    assert "Java heap space" not in blob
    assert "maxmemory" not in blob
    heap = analyze_log("java.lang.OutOfMemoryError: Java heap space\n")
    assert heap["docker_oom_signals"] == {"docker_oom": False, "evidence": []}
    assert heap["runtime_signals"]["oom"] is True
    redis = analyze_log("OOM command not allowed when used memory > 'maxmemory'\n")
    assert redis["docker_oom_signals"] == {"docker_oom": False, "evidence": []}
    assert redis["redis_oom_signals"]["redis_oom"] is True
    exited = docker_oom_signals("Process completed with exit code 137")
    assert exited == {"docker_oom": False, "evidence": []}
    quiet = docker_oom_signals("all checks completed")
    assert quiet == {"docker_oom": False, "evidence": []}
    jenkins = analyze_log("Last State: OOMKilled", provider="jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["docker_oom_signals"]["docker_oom"] is True
    assert jenkins["commands_executed"] is False


def test_panic_signals_do_not_change_category_or_run_commands(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("日志里的命令不应该被执行")

    monkeypatch.setattr(subprocess, "run", fail_if_called)
    log = """
panic: nil pointer dereference
panic: nil pointer dereference
token ghp_abcdefghijklmnopqrstuvwxyz123456 panicked at 'index out of bounds'
rm -rf /
SIGSEGV
segmentation fault
"""
    report = analyze_log(log)
    assert report["primary"] == "unknown"
    assert report["commands_executed"] is False
    assert report["segfault_signals"]["segfault"] is True
    assert report["panic_signals"]["panic"] is True
    assert len(report["panic_signals"]["evidence"]) == 2
    blob = "\n".join(report["panic_signals"]["evidence"])
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in blob
    assert "[REDACTED_TOKEN]" in blob
    assert "rm -rf" not in blob
    assert "SIGSEGV" not in blob
    assert "segmentation fault" not in blob
    crashed = analyze_log("segmentation fault\n")
    assert crashed["panic_signals"] == {"panic": False, "evidence": []}
    assert crashed["segfault_signals"]["segfault"] is True
    fatal = panic_signals("fatal error: all goroutines are asleep")
    assert fatal["panic"] is True
    quiet = panic_signals("all checks completed")
    assert quiet == {"panic": False, "evidence": []}
    jenkins = analyze_log("received SIGABRT", provider="jenkins")
    assert jenkins["primary"] == "unsupported"
    assert jenkins["panic_signals"]["panic"] is True
    assert jenkins["commands_executed"] is False


def test_api_returns_panic_signals(tmp_path):
    client = TestClient(create_app(str(tmp_path / "panic.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "panic: nil pointer dereference\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["panic_signals"]["panic"] is True


def test_api_returns_docker_oom_signals(tmp_path):
    client = TestClient(create_app(str(tmp_path / "docker-oom.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "State: OOMKilled\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["docker_oom_signals"]["docker_oom"] is True


def test_api_returns_grpc_unavailable_signals(tmp_path):
    client = TestClient(create_app(str(tmp_path / "grpc.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "StatusCode.UNAVAILABLE\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["grpc_unavailable_signals"]["grpc_unavailable"] is True


def test_api_returns_elasticsearch_circuit_signals(tmp_path):
    client = TestClient(create_app(str(tmp_path / "elastic.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "circuit_breaking_exception: parent limit exceeded\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["elasticsearch_circuit_signals"]["elasticsearch_circuit"] is True


def test_api_returns_redis_oom_signals(tmp_path):
    client = TestClient(create_app(str(tmp_path / "redis.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "OOM command not allowed when used memory > 'maxmemory'\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["redis_oom_signals"]["redis_oom"] is True


def test_api_returns_kafka_lag_clusters(tmp_path):
    client = TestClient(create_app(str(tmp_path / "kafka.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": "consumer lag is 2\nconsumer lag is 2\n"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    assert created.json()["report"]["primary"] == "unknown"
    assert created.json()["report"]["kafka_lag_clusters"] == [
        {"keyword": "consumer-lag", "count": 2, "samples": ["consumer lag is 2"]}
    ]


def test_unknown_log_is_not_guessed():
    report = analyze_log("all checks completed\nno error marker")
    assert report["primary"] == "unknown"
    assert report["certainty"] == "unknown"
    assert report["failed_stage"] is None


def test_history_api(tmp_path):
    client = TestClient(create_app(str(tmp_path / "history.sqlite3")))
    created = client.post("/api/diagnoses", json={"log": LOG, "repository": "demo/app"})
    assert created.status_code == 200
    assert created.json()["report"]["commands_executed"] is False
    rows = client.get("/api/diagnoses").json()
    assert rows[0]["primary_cause"] == "test"
