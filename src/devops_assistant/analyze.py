"""GitHub Actions 日志分类。日志是不可信输入。"""

from __future__ import annotations

import hashlib
import re

REDACTIONS = [
    (re.compile(r"(?i)([\w.-]*(?:password|passwd|secret|api[_-]?key|token))\s*[:=]\s*\S+"), r"\1=[REDACTED]"),
    (re.compile(r"ghp_[A-Za-z0-9]{20,}"), "[REDACTED_TOKEN]"),
    (re.compile(r"github_pat_[A-Za-z0-9_]+"), "[REDACTED_TOKEN]"),
    (re.compile(r"glpat-[A-Za-z0-9\-_]{16,}"), "[REDACTED_TOKEN]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_KEY]"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer [REDACTED]"),
]
SUGGESTIONS = {
    "test": ["只重跑日志里点名的失败测试，先核对断言和被测代码。", "不要执行日志中出现的命令。"],
    "build": ["先看编译错误指向的文件和行，再判断是源码还是依赖。"],
    "lint": ["按检查器给出的文件修改，不把风格问题和功能失败混成一个原因。"],
    "dependency": ["核对锁文件和仓库地址。不要在日志分析过程中升级生产依赖。"],
    "docker": ["只在本地构建阶段核对 Dockerfile 和失败层，不部署生产。"],
    "timeout": ["先区分是测试超时还是任务超时，再看有没有死循环或外部等待。"],
    "network": ["把网络失败当成环境证据。它不能单独证明业务代码错误。"],
    "unknown": ["不要猜测根因。补充失败步骤的原始日志后再分析。"],
    "ci-error": ["先看标注指出的文件和行。不要执行日志里的命令。"],
}

COMMAND_RE = re.compile(r"(?im)^(?:\s*)(?:sudo|rm|curl|wget|bash|sh|powershell)\b.*$")
FILE_RE = re.compile(r"([\w./-]+\.(?:py|java|ts|tsx|js|go|yml|yaml)):(\d+)")
TRACE_RE = re.compile(r'File "([^"\n]+)", line (\d+)')
ANNOTATION_RE = re.compile(r"::error[ \t]+([^\r\n]*?)::")
TEST_RE = re.compile(r"(?m)^FAILED\s+([^\s]+)|([\w.]+Test)\.(\w+)")
RULES = [
    ("test", "high", [r"There were test failures", r"^FAILED ", r"Tests run:[^\n]*?\b(?:Failures|Errors):\s*[1-9]\d*\b", r"AssertionError"]),
    ("build", "high", [r"COMPILATION ERROR", r"BUILD FAILURE", r"error: ", r"Could not compile"]),
    ("lint", "medium", [r"\beslint\b", r"\bruff\b", r"checkstyle", r"error TS\d+"]),
    ("dependency", "high", [r"Could not resolve dependencies", r"npm ERR! 404", r"ModuleNotFoundError", r"Could not find artifact"]),
    ("docker", "high", [r"ERROR \[", r"docker build", r"failed to solve"]),
    ("timeout", "high", [r"timed out", r"TimeoutException", r"The job has exceeded the maximum"]),
    ("network", "medium", [r"ECONNREFUSED", r"Could not resolve host", r"Network is unreachable", r"Temporary failure in name resolution"]),
    ("ci-error", "high", [r"##\[error\]", r"(?m)^::error\b"]),
]
GITLAB_RULES = RULES + [
    ("job-failed", "high", [r"ERROR: Job failed"]),
]
SUPPORTED = {"github-actions", "gitlab-ci"}


def redact(text: str) -> str:
    cleaned = text
    for pattern, replacement in REDACTIONS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def _clip(text: str, limit: int = 200_000) -> str:
    if len(text) <= limit:
        return text
    head = text[:20_000]
    tail = text[-80_000:]
    return head + "\n...[日志已截断]...\n" + tail


def _clean_stage(title: str) -> str:
    title = title.strip()
    if title.lower().startswith("run "):
        title = title[4:].strip()
    return title[:120]


def _github_error(line: str) -> bool:
    stripped = line.strip()
    if "##[error]" in stripped or stripped.startswith("::error"):
        return True
    if stripped.startswith("FAILED "):
        return True
    if "There were test failures" in stripped:
        return True
    if "BUILD FAILURE" in stripped or "COMPILATION ERROR" in stripped:
        return True
    status = re.search(r"\bProcess completed with exit code\s+(-?[0-9]+)\b", stripped)
    return bool(status and status.group(1).lstrip("-0"))


def _jenkins_failure(line: str) -> bool:
    lowered = line.lower()
    status = re.search(r"\bscript returned exit code\s+(-?[0-9]+)\b", lowered)
    return (
        "marked build as failure" in lowered
        or "finished: failure" in lowered
        or line.startswith("ERROR:")
        or bool(status and status.group(1).lstrip("-0"))
    )


def _log_lines(log: str) -> list[str]:
    lines = []
    for raw in log.splitlines():
        line = re.sub(r"\x1b\[[0-9;]*m", "", raw)
        line = re.sub(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})\s+", "", line).strip()
        if line:
            lines.append(line)
    return lines


OOM_RE = re.compile(
    r"(?i)(?:OutOfMemoryError|Java heap space|oom-kill|Out of memory|Cannot allocate memory|Killed process\b)"
)
EXIT_RE = re.compile(
    r"(?i)\b(?:exit(?:ed)?(?:\s+with)?\s+(?:code|status)|Process completed with exit code)\s*[:=]?\s*(\d+)\b"
)


FLAKY_FAMILIES = (
    ("flaky", re.compile(r"(?i)\bflaky\b|\bflakiness\b")),
    ("intermittent", re.compile(r"(?i)\bintermittent(?:ly)?\b")),
    ("retry", re.compile(r"(?i)passed on retry|passed after retry|failed then passed|re-?runs? failed tests?")),
)


def flaky_clusters(log: str) -> list[dict]:
    """把不稳定测试的关键字归成几组。一条日志只计入最先匹配的一组。不执行命令，也不改失败类别。"""
    counts = {name: 0 for name, _pattern in FLAKY_FAMILIES}
    samples: dict[str, list[str]] = {name: [] for name, _pattern in FLAKY_FAMILIES}
    seen = {name: set() for name, _pattern in FLAKY_FAMILIES}
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()[:240]
        for name, pattern in FLAKY_FAMILIES:
            if not pattern.search(normalized):
                continue
            counts[name] += 1
            key = normalized.casefold()
            if key not in seen[name] and len(samples[name]) < 3:
                seen[name].add(key)
                samples[name].append(normalized)
            break
    return [
        {"keyword": name, "count": counts[name], "samples": samples[name]}
        for name, _pattern in FLAKY_FAMILIES
        if counts[name]
    ]


TLS_RE = re.compile(
    r"(?i)(?:"
    r"certificate verify failed"
    r"|SSLCertVerificationError"
    r"|CERTIFICATE_VERIFY_FAILED"
    r"|x509:\s*certificate"
    r"|certificate has expired"
    r"|self[- ]signed certificate"
    r"|unable to get local issuer"
    r"|PKIX path building failed"
    r"|tls handshake"
    r"|ssl handshake"
    r"|handshake failure"
    r"|\bSSLError\b"
    r")"
)


def tls_signals(log: str) -> dict:
    """识别证书校验和 TLS 握手失败。只读日志，不执行命令，也不改失败类别。"""
    evidence: list[str] = []
    seen: set[str] = set()
    hit = False
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()[:240]
        if not TLS_RE.search(normalized):
            continue
        hit = True
        key = normalized.casefold()
        if key not in seen and len(evidence) < 3:
            seen.add(key)
            evidence.append(normalized)
    return {"tls": hit, "evidence": evidence}


DISK_RE = re.compile(
    r"(?i)(?:"
    r"no space left on device"
    r"|not enough space on the disk"
    r"|\bENOSPC\b"
    r"|disk(?:\s+is)?\s+full"
    r")"
)


def disk_signals(log: str) -> dict:
    """识别磁盘写满。只读日志，不执行命令，也不改失败类别。"""
    evidence: list[str] = []
    seen: set[str] = set()
    hit = False
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()
        match = DISK_RE.search(normalized)
        if not match:
            continue
        # Keep the matched signal in bounded evidence, even on long CI lines.
        start = max(0, match.end() - 240)
        normalized = normalized[start:start + 240]
        hit = True
        key = normalized.casefold()
        if key not in seen and len(evidence) < 3:
            seen.add(key)
            evidence.append(normalized)
    return {"disk_full": hit, "evidence": evidence}


RATE_FAMILIES = (
    ("429", re.compile(r"(?i)\b429\b")),
    ("rate-limit", re.compile(r"(?i)rate[- ]limit(?:ed|ing)?|too many requests|\bRetry-After\b")),
)


def rate_limit_clusters(log: str) -> list[dict]:
    """把 429 和限流说法归成几组。一条日志只计入最先匹配的一组。不执行命令，也不改失败类别。"""
    counts = {name: 0 for name, _pattern in RATE_FAMILIES}
    samples: dict[str, list[str]] = {name: [] for name, _pattern in RATE_FAMILIES}
    seen = {name: set() for name, _pattern in RATE_FAMILIES}
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()
        for name, pattern in RATE_FAMILIES:
            match = pattern.search(normalized)
            if not match:
                continue
            counts[name] += 1
            start = max(0, match.end() - 240)
            normalized = normalized[start:start + 240]
            key = normalized.casefold()
            if key not in seen[name] and len(samples[name]) < 3:
                seen[name].add(key)
                samples[name].append(normalized)
            break
    return [
        {"keyword": name, "count": counts[name], "samples": samples[name]}
        for name, _pattern in RATE_FAMILIES
        if counts[name]
    ]


CONNECT_FAMILIES = (
    ("ECONNREFUSED", re.compile(r"(?i)\bECONNREFUSED\b")),
    ("connection-refused", re.compile(r"(?i)\bconnection[- ]?refused(?:error)?\b|\bactively refused\b")),
)


def connection_refused_clusters(log: str) -> list[dict]:
    """把连接被拒绝归成几组。一条日志只计入最先匹配的一组。不执行命令，也不改失败类别。"""
    counts = {name: 0 for name, _pattern in CONNECT_FAMILIES}
    samples: dict[str, list[str]] = {name: [] for name, _pattern in CONNECT_FAMILIES}
    seen = {name: set() for name, _pattern in CONNECT_FAMILIES}
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()[:240]
        for name, pattern in CONNECT_FAMILIES:
            if not pattern.search(normalized):
                continue
            counts[name] += 1
            key = normalized.casefold()
            if key not in seen[name] and len(samples[name]) < 3:
                seen[name].add(key)
                samples[name].append(normalized)
            break
    return [
        {"keyword": name, "count": counts[name], "samples": samples[name]}
        for name, _pattern in CONNECT_FAMILIES
        if counts[name]
    ]


DNS_FAMILIES = (
    ("ENOTFOUND", re.compile(r"(?i)\bENOTFOUND\b|\bEAI_AGAIN\b")),
    (
        "name-resolution",
        re.compile(
            r"(?i)(?:"
            r"could not resolve host"
            r"|name or service not known"
            r"|temporary failure in name resolution"
            r"|nodename nor servname"
            r"|getaddrinfo"
            r"|\bNXDOMAIN\b"
            r"|unknown\s*host"
            r"|no such host"
            r")"
        ),
    ),
)


def dns_clusters(log: str) -> list[dict]:
    """把域名解析失败归成几组。一条日志只计入最先匹配的一组。不执行命令，也不改失败类别。"""
    counts = {name: 0 for name, _pattern in DNS_FAMILIES}
    samples: dict[str, list[str]] = {name: [] for name, _pattern in DNS_FAMILIES}
    seen = {name: set() for name, _pattern in DNS_FAMILIES}
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()[:240]
        for name, pattern in DNS_FAMILIES:
            if not pattern.search(normalized):
                continue
            counts[name] += 1
            key = normalized.casefold()
            if key not in seen[name] and len(samples[name]) < 3:
                seen[name].add(key)
                samples[name].append(normalized)
            break
    return [
        {"keyword": name, "count": counts[name], "samples": samples[name]}
        for name, _pattern in DNS_FAMILIES
        if counts[name]
    ]


PERMISSION_RE = re.compile(
    r"(?i)(?:"
    r"\bEACCES\b"
    r"|\bEPERM\b"
    r"|permission[- ]?denied"
    r"|access is denied"
    r"|operation not permitted"
    r")"
)


def permission_signals(log: str) -> dict:
    """识别权限不足。只读日志，不执行命令，也不改失败类别。"""
    evidence: list[str] = []
    seen: set[str] = set()
    hit = False
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()[:240]
        if not PERMISSION_RE.search(normalized):
            continue
        hit = True
        key = normalized.casefold()
        if key not in seen and len(evidence) < 3:
            seen.add(key)
            evidence.append(normalized)
    return {"permission_denied": hit, "evidence": evidence}


SEGFAULT_RE = re.compile(r"(?i)(?:\bSIGSEGV\b|segmentation fault|\bsegfault\b)")


def segfault_signals(log: str) -> dict:
    """识别段错误。只读日志，不执行命令，也不改失败类别。"""
    evidence: list[str] = []
    seen: set[str] = set()
    hit = False
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()[:240]
        if not SEGFAULT_RE.search(normalized):
            continue
        hit = True
        key = normalized.casefold()
        if key not in seen and len(evidence) < 3:
            seen.add(key)
            evidence.append(normalized)
    return {"segfault": hit, "evidence": evidence}


NPM_FAMILIES = (
    ("ERESOLVE", re.compile(r"(?i)\bERESOLVE\b")),
    ("peer-dep", re.compile(r"(?i)peer[- ]dependenc(?:y|ies)|npm ERR!.*\bpeer\b")),
)


def npm_peer_clusters(log: str) -> list[dict]:
    """把 npm 对等依赖冲突归成几组。一条日志只计入最先匹配的一组。不执行命令，也不改失败类别。"""
    counts = {name: 0 for name, _pattern in NPM_FAMILIES}
    samples: dict[str, list[str]] = {name: [] for name, _pattern in NPM_FAMILIES}
    seen = {name: set() for name, _pattern in NPM_FAMILIES}
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()[:240]
        for name, pattern in NPM_FAMILIES:
            if not pattern.search(normalized):
                continue
            counts[name] += 1
            key = normalized.casefold()
            if key not in seen[name] and len(samples[name]) < 3:
                seen[name].add(key)
                samples[name].append(normalized)
            break
    return [
        {"keyword": name, "count": counts[name], "samples": samples[name]}
        for name, _pattern in NPM_FAMILIES
        if counts[name]
    ]


PIP_FAMILIES = (
    ("resolution-impossible", re.compile(r"(?i)\bResolutionImpossible\b")),
    ("no-matching-distribution", re.compile(r"(?i)could not find a version that satisfies")),
)


def pip_conflict_clusters(log: str) -> list[dict]:
    """把 pip 依赖解析冲突归成几组。一条日志只计入最先匹配的一组。不执行命令，也不改失败类别。"""
    counts = {name: 0 for name, _pattern in PIP_FAMILIES}
    samples: dict[str, list[str]] = {name: [] for name, _pattern in PIP_FAMILIES}
    seen = {name: set() for name, _pattern in PIP_FAMILIES}
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()[:240]
        for name, pattern in PIP_FAMILIES:
            if not pattern.search(normalized):
                continue
            counts[name] += 1
            key = normalized.casefold()
            if key not in seen[name] and len(samples[name]) < 3:
                seen[name].add(key)
                samples[name].append(normalized)
            break
    return [
        {"keyword": name, "count": counts[name], "samples": samples[name]}
        for name, _pattern in PIP_FAMILIES
        if counts[name]
    ]


KAFKA_FAMILIES = (
    ("consumer-lag", re.compile(r"(?i)\bconsumer[- ]lag\b")),
    ("records-lag", re.compile(r"(?i)\brecords[- ]lag(?:[- ]max)?\b|\bmax[- ]lag\b")),
)


REDIS_OOM_RE = re.compile(
    r"(?i)(?:\boom command not allowed\b|\bused memory > '?maxmemory'?\b|redis\b.{0,48}\bout of memory\b)"
)


def redis_oom_signals(log: str) -> dict:
    """识别 Redis 内存写满。只读日志，不执行命令，也不改失败类别。"""
    evidence: list[str] = []
    seen: set[str] = set()
    hit = False
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()[:240]
        if not REDIS_OOM_RE.search(normalized):
            continue
        hit = True
        key = normalized.casefold()
        if key not in seen and len(evidence) < 3:
            seen.add(key)
            evidence.append(normalized)
    return {"redis_oom": hit, "evidence": evidence}


ES_CIRCUIT_RE = re.compile(
    r"(?i)(?:circuit_breaking_exception|\[parent\] data too large|\belasticsearch\b.{0,80}circuit[- ]breaker)"
)


def elasticsearch_circuit_signals(log: str) -> dict:
    """识别 Elasticsearch 断路器。只读日志，不执行命令，也不改失败类别。"""
    evidence: list[str] = []
    seen: set[str] = set()
    hit = False
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()[:240]
        if not ES_CIRCUIT_RE.search(normalized):
            continue
        hit = True
        key = normalized.casefold()
        if key not in seen and len(evidence) < 3:
            seen.add(key)
            evidence.append(normalized)
    return {"elasticsearch_circuit": hit, "evidence": evidence}


GRPC_UNAVAILABLE_RE = re.compile(
    r"(?i)(?:statuscode\.unavailable|rpc error: code = unavailable|\bgrpc\b.{0,48}\bunavailable\b)"
)


def grpc_unavailable_signals(log: str) -> dict:
    """识别 gRPC UNAVAILABLE。只读日志，不执行命令，也不改失败类别。"""
    evidence: list[str] = []
    seen: set[str] = set()
    hit = False
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()[:240]
        if not GRPC_UNAVAILABLE_RE.search(normalized):
            continue
        hit = True
        key = normalized.casefold()
        if key not in seen and len(evidence) < 3:
            seen.add(key)
            evidence.append(normalized)
    return {"grpc_unavailable": hit, "evidence": evidence}


DOCKER_OOM_RE = re.compile(r"(?i)\boomkilled\b")


def docker_oom_signals(log: str) -> dict:
    """识别容器 OOMKilled。只读日志，不执行命令，也不改失败类别。"""
    evidence: list[str] = []
    seen: set[str] = set()
    hit = False
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()[:240]
        if not DOCKER_OOM_RE.search(normalized):
            continue
        hit = True
        key = normalized.casefold()
        if key not in seen and len(evidence) < 3:
            seen.add(key)
            evidence.append(normalized)
    return {"docker_oom": hit, "evidence": evidence}


PANIC_RE = re.compile(r"(?i)(?:\bpanic:\s|\bpanicked at\b|\bfatal error:\s|\bSIGABRT\b)")


def panic_signals(log: str) -> dict:
    """识别 panic 和 SIGABRT。只读日志，不执行命令，也不改失败类别。"""
    evidence: list[str] = []
    seen: set[str] = set()
    hit = False
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()[:240]
        if not PANIC_RE.search(normalized):
            continue
        hit = True
        key = normalized.casefold()
        if key not in seen and len(evidence) < 3:
            seen.add(key)
            evidence.append(normalized)
    return {"panic": hit, "evidence": evidence}


def kafka_lag_clusters(log: str) -> list[dict]:
    """把 Kafka 消费滞后归成几组。一条日志只计入最先匹配的一组。不执行命令，也不改失败类别。"""
    counts = {name: 0 for name, _pattern in KAFKA_FAMILIES}
    samples: dict[str, list[str]] = {name: [] for name, _pattern in KAFKA_FAMILIES}
    seen = {name: set() for name, _pattern in KAFKA_FAMILIES}
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()[:240]
        for name, pattern in KAFKA_FAMILIES:
            if not pattern.search(normalized):
                continue
            counts[name] += 1
            key = normalized.casefold()
            if key not in seen[name] and len(samples[name]) < 3:
                seen[name].add(key)
                samples[name].append(normalized)
            break
    return [
        {"keyword": name, "count": counts[name], "samples": samples[name]}
        for name, _pattern in KAFKA_FAMILIES
        if counts[name]
    ]


def runtime_signals(log: str) -> dict:
    """识别内存耗尽和非零退出码。只读日志，不执行里面的命令，也不把命中写成已验证根因。"""
    oom_lines: list[str] = []
    seen_oom: set[str] = set()
    codes: list[int] = []
    for line in _log_lines(redact(_clip(log))):
        normalized = re.sub(r"\s+", " ", line).strip()[:240]
        line_codes = [int(match.group(1)) for match in EXIT_RE.finditer(normalized)]
        for number in line_codes:
            if number not in codes and len(codes) < 8:
                codes.append(number)
        if OOM_RE.search(normalized) or 137 in line_codes:
            key = normalized.casefold()
            if key not in seen_oom and len(oom_lines) < 3:
                seen_oom.add(key)
                oom_lines.append(normalized)
    return {
        "oom": bool(oom_lines),
        "oom_evidence": oom_lines,
        "exit_codes": codes,
        "nonzero_exit": any(code != 0 for code in codes),
    }


ERROR_LINE_RE = re.compile(
    r"(?i)("
    r"##\[error\]"
    r"|^::error\b"
    r"|^FAILED\s"
    r"|\bERROR\s*:"
    r"|\bAssertionError\b"
    r"|\bException\b"
    r"|OutOfMemory"
    r"|Java heap space"
    r"|oom-kill"
    r"|exit code"
    r"|exit status"
    r"|There were test failures"
    r"|BUILD FAILURE"
    r"|COMPILATION ERROR"
    r")"
)


def _is_error_line(line: str) -> bool:
    return ERROR_LINE_RE.search(line) is not None


def repeated_error_lines(log: str, limit: int = 5) -> list[dict]:
    """统计重复出现的错误行。只计数，不执行日志里的命令。只出现一次的行不列出。"""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        return []
    size = min(limit, 20)
    counts: dict[str, int] = {}
    first: dict[str, str] = {}
    for line in _log_lines(redact(_clip(log))):
        if not _is_error_line(line):
            continue
        normalized = re.sub(r"\s+", " ", line).strip()
        key = normalized.casefold()
        if key not in counts:
            counts[key] = 0
            first[key] = normalized[:240]
        counts[key] += 1
    # Dictionaries retain first occurrence; stable sort preserves that order on ties.
    repeated = [key for key in counts if counts[key] >= 2]
    repeated.sort(key=counts.__getitem__, reverse=True)
    return [{"line": first[key], "count": counts[key]} for key in repeated[:size]]


def failure_stage(log: str, provider: str) -> str | None:
    """取出失败发生时最近的步骤名。Jenkins 只提取步骤，不把日志判成已支持的失败类型。"""
    lines = _log_lines(log)
    if provider == "github-actions":
        stack: list[str] = []
        last = None
        for line in lines:
            if "##[endgroup]" in line or line == "::endgroup::":
                if stack:
                    stack.pop()
                continue
            title = line.removeprefix("::group::") if line.startswith("::group::") else None
            for marker in ("##[group]", "##[section]"):
                if marker in line:
                    title = line.split(marker, 1)[1]
                    break
            if title is not None:
                name = _clean_stage(title)
                if name:
                    stack.append(name)
                    last = name
                continue
            if _github_error(line) and (stack or last):
                return stack[-1] if stack else last
        return None
    if provider == "jenkins":
        current = None
        for line in lines:
            matched = re.search(r"\[Pipeline\]\s+\{\s+\(([^)]+)\)", line)
            quoted = re.search(r'Stage\s+"([^"]+)"', line)
            if matched or (quoted and "skipped" not in line.lower()):
                current = (matched.group(1) if matched else quoted.group(1)).strip()[:120]
                continue
            if current and _jenkins_failure(line):
                return current
        return None
    return None


def fingerprint(log: str) -> str:
    """先脱敏，再去掉时间和提交号，得到可比较的失败指纹。"""
    lines = []
    for raw in redact(log).splitlines():
        line = re.sub(r"\x1b\[[0-9;]*m", "", raw)
        line = re.sub(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?", " ", line)
        line = re.sub(r"\b[0-9a-f]{40}\b", "<sha>", line)
        line = re.sub(
            r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
            "<uuid>",
            line,
            flags=re.IGNORECASE,
        )
        line = re.sub(r"\s+", " ", line).strip()
        if line:
            lines.append(line)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def analyze_log(log: str, provider: str = "github-actions", error_limit: int = 5) -> dict:
    redacted = redact(_clip(log))
    stage = failure_stage(redacted, provider)
    repeated = repeated_error_lines(log, error_limit)
    signals = runtime_signals(log)
    clusters = flaky_clusters(log)
    tls = tls_signals(log)
    disk = disk_signals(log)
    limited = rate_limit_clusters(log)
    refused = connection_refused_clusters(log)
    dns = dns_clusters(log)
    denied = permission_signals(log)
    crashed = segfault_signals(log)
    peers = npm_peer_clusters(log)
    pip_conflicts = pip_conflict_clusters(log)
    lagged = kafka_lag_clusters(log)
    redis_oom = redis_oom_signals(log)
    elastic = elasticsearch_circuit_signals(log)
    grpc_down = grpc_unavailable_signals(log)
    docker_oom = docker_oom_signals(log)
    panicked = panic_signals(log)
    if provider not in SUPPORTED:
        return {
            "provider": provider,
            "primary": "unsupported",
            "certainty": "unknown",
            "summary": "当前只解析 GitHub Actions 和 GitLab CI 日志。Jenkins 等其他格式会原样标成未支持，避免误判成同一类原因。",
            "categories": [],
            "files": [],
            "tests": [],
            "untrusted_commands": [],
            "commands_executed": False,
            "suggestions": SUGGESTIONS["unknown"],
            "redacted_log": redacted,
            "fingerprint": fingerprint(log),
            "failed_stage": stage,
            "repeated_errors": repeated,
            "runtime_signals": signals,
            "flaky_clusters": clusters,
            "tls_signals": tls,
            "disk_signals": disk,
            "rate_limit_clusters": limited,
            "connection_refused_clusters": refused,
            "dns_clusters": dns,
            "permission_signals": denied,
            "segfault_signals": crashed,
            "npm_peer_clusters": peers,
            "pip_conflict_clusters": pip_conflicts,
            "kafka_lag_clusters": lagged,
            "redis_oom_signals": redis_oom,
            "elasticsearch_circuit_signals": elastic,
            "grpc_unavailable_signals": grpc_down,
            "docker_oom_signals": docker_oom,
            "panic_signals": panicked,
        }
    categories = []
    rules = GITLAB_RULES if provider == "gitlab-ci" else RULES
    for name, severity, patterns in rules:
        hits = []
        for pattern in patterns:
            match = re.search(pattern, redacted, re.MULTILINE)
            if match:
                hits.append(match.group(0)[:240])
        if hits:
            categories.append({"name": name, "severity": severity, "evidence": hits[:3], "certainty": "pattern"})
    files = [{"path": item[0], "line": int(item[1])} for item in FILE_RE.findall(redacted)[:20]]
    files.extend({"path": path, "line": int(line)} for path, line in TRACE_RE.findall(redacted)[:20])
    for header in ANNOTATION_RE.findall(redacted):
        fields = dict(part.split("=", 1) for part in header.split(",") if "=" in part)
        path, line = fields.get("file"), fields.get("line", "")
        if path and re.fullmatch(r"[0-9]{1,10}", line):
            files.append({"path": path, "line": int(line)})
    files = files[:20]
    tests = []
    for failed, cls, method in TEST_RE.findall(redacted):
        if failed:
            tests.append(failed)
        elif cls:
            tests.append(f"{cls}.{method}")
    commands = [line.strip()[:200] for line in COMMAND_RE.findall(redacted)]
    if categories:
        primary = categories[0]
        source = "GitLab CI" if provider == "gitlab-ci" else "GitHub Actions"
        summary = f"{source} 日志匹配到 {primary['name']} 失败模式。这是规则命中，不是已经验证的根因。"
        certainty = "pattern"
    else:
        primary = {"name": "unknown", "severity": "info", "evidence": [], "certainty": "unknown"}
        summary = "没有匹配到已知失败类型。不能把猜测写成原因。"
        certainty = "unknown"
    return {
        "provider": provider,
        "primary": primary["name"],
        "severity": primary["severity"],
        "certainty": certainty,
        "summary": summary,
        "categories": categories,
        "files": files,
        "tests": tests[:20],
        "untrusted_commands": commands[:20],
        "commands_executed": False,
        "suggestions": SUGGESTIONS.get(primary["name"], SUGGESTIONS["unknown"]),
        "redacted_log": redacted,
        "fingerprint": fingerprint(log),
        "failed_stage": stage,
        "repeated_errors": repeated,
        "runtime_signals": signals,
        "flaky_clusters": clusters,
        "tls_signals": tls,
        "disk_signals": disk,
        "rate_limit_clusters": limited,
        "connection_refused_clusters": refused,
        "dns_clusters": dns,
        "permission_signals": denied,
        "segfault_signals": crashed,
        "npm_peer_clusters": peers,
        "pip_conflict_clusters": pip_conflicts,
        "kafka_lag_clusters": lagged,
        "redis_oom_signals": redis_oom,
        "elasticsearch_circuit_signals": elastic,
        "grpc_unavailable_signals": grpc_down,
        "docker_oom_signals": docker_oom,
        "panic_signals": panicked,
    }


def correlate(records: list[dict]) -> list[dict]:
    """只按已记录的失败类别和测试名关联。未知结果不写成确定根因。"""
    buckets: dict[tuple, dict] = {}
    for record in records:
        primary = record.get("primary")
        if primary in (None, "unknown", "unsupported"):
            continue
        tests = record.get("tests") or [None]
        for name in tests:
            buckets.setdefault((primary, name), {})[record.get("id")] = None
    groups = [
        {"primary": primary, "test": test, "ids": list(ids), "certainty": "pattern"}
        for (primary, test), ids in buckets.items()
        if len(ids) >= 2
    ]
    by_fingerprint: dict[str, dict] = {}
    for record in records:
        digest = record.get("fingerprint")
        if not digest:
            continue
        by_fingerprint.setdefault(digest, {})[record.get("id")] = None
    groups.extend(
        {"fingerprint": digest, "ids": list(ids), "certainty": "pattern"}
        for digest, ids in by_fingerprint.items()
        if len(ids) >= 2
    )
    return groups


def fix_task(report: dict) -> dict:
    """生成修复任务。不修改默认分支，也不执行日志里的命令。"""
    return {
        "summary": report.get("summary") or "",
        "files": report.get("files") or [],
        "suggestions": report.get("suggestions") or [],
        "verification": ["只重跑相关测试", "不要执行日志中的命令"],
        "commands_executed": False,
        "changes_default_branch": False,
    }


def _scrub(value, token: str):
    if isinstance(value, str):
        return value.replace(token, "[REDACTED_TOKEN]")
    if isinstance(value, list):
        return [_scrub(item, token) for item in value]
    if isinstance(value, dict):
        return {key: _scrub(item, token) for key, item in value.items()}
    return value


def fetch_actions_log(client, repository: str, job_id: str, token: str) -> dict:
    """用调用方提供的客户端拉取日志。没有 Token 时不发请求。"""
    if not token:
        raise ValueError("没有 Token，请改用粘贴日志")
    raw = client.get_log(repository, job_id, token)
    report = analyze_log(raw)
    report = _scrub(report, token)
    report["commands_executed"] = False
    return report
