# 变更记录

## 0.1.28

- 诊断结果增加 `pip_conflict_clusters`：按 ResolutionImpossible 和 could not find a version that satisfies 归类 pip 依赖解析冲突。一条日志只计入最先匹配的一组。npm 的 ERESOLVE 和 peer dependency 不记成这个问题。不改失败类别，也不执行日志里的命令。

## 0.1.27

- 诊断结果增加 `panic_signals`：识别 panic、panicked at、fatal error 和 SIGABRT。SIGSEGV 和 segmentation fault 不记成这个问题。这是规则命中，不改失败类别，也不执行日志里的命令。

## 0.1.26

- 诊断结果增加 `docker_oom_signals`：识别容器被 OOMKilled。Java 堆内存耗尽、Redis 内存写满，以及单独的退出码 137，不记成这个问题。这是规则命中，不改失败类别，也不执行日志里的命令。

## 0.1.25

- 诊断结果增加 `grpc_unavailable_signals`：识别 gRPC 不可用，包括 StatusCode.UNAVAILABLE、`rpc error: code = Unavailable`，以及 grpc 与 UNAVAILABLE 出现在同一行。普通的 Service Unavailable 和 connection refused 不记成这个问题。这是规则命中，不改失败类别，也不执行日志里的命令。

## 0.1.24

- 诊断结果增加 `elasticsearch_circuit_signals`：识别 Elasticsearch 断路器，包括 circuit_breaking_exception、`[parent] Data too large`，以及带 elasticsearch 的 circuit breaker。Java 堆内存耗尽不记成这个问题。这是规则命中，不改失败类别，也不执行日志里的命令。

## 0.1.23

- 诊断结果增加 `redis_oom_signals`：识别 Redis 内存写满，包括 OOM command not allowed、used memory > maxmemory，以及 Redis out of memory。Java 堆内存耗尽不记成这个问题。这是规则命中，不改失败类别，也不执行日志里的命令。

## 0.1.22

- 诊断结果增加 `kafka_lag_clusters`：按 consumer lag 和 records lag / max lag 归类消费滞后。一条日志只计入最先匹配的一组。不改失败类别，也不执行日志里的命令。

## 0.1.21

- 诊断结果增加 `npm_peer_clusters`：按 ERESOLVE 和 peer dependency（含 npm ERR! peer）归类对等依赖冲突。一条日志只计入最先匹配的一组。不改失败类别，也不执行日志里的命令。

## 0.1.20

- 诊断结果增加 `segfault_signals`：识别段错误，包括 SIGSEGV、segmentation fault 和 segfault。这是规则命中，不改失败类别，也不执行日志里的命令。

## 0.1.19

- 诊断结果增加 `permission_signals`：识别权限不足，包括 Permission denied、EACCES、EPERM、Access is denied 和 operation not permitted。这是规则命中，不改失败类别，也不执行日志里的命令。

## 0.1.18

- 诊断结果增加 `dns_clusters`：按 ENOTFOUND 和域名解析失败归类日志。一条日志只计入最先匹配的一组。不改失败类别，也不执行日志里的命令。

## 0.1.17

- 诊断结果增加 `connection_refused_clusters`：按 ECONNREFUSED 和 connection refused（含 ConnectionRefusedError、actively refused）归类日志里的连接被拒绝。一条日志只计入最先匹配的一组。不改失败类别，也不执行日志里的命令。

## 0.1.16

- 诊断结果增加 `rate_limit_clusters`：按 429 和 rate limit 归类日志里的限流说法。一条日志只计入最先匹配的一组。不改失败类别，也不执行日志里的命令。

## 0.1.15

- 诊断结果增加 `disk_signals`：识别磁盘写满，包括 No space left on device、ENOSPC 和 disk full。这是规则命中，不改失败类别，也不执行日志里的命令。

## 0.1.14

- 诊断结果增加 `tls_signals`：识别证书校验失败和 TLS 握手失败。这是规则命中，不改失败类别，也不执行日志里的命令。

## 0.1.13

- 诊断结果增加 `flaky_clusters`：按 flaky、intermittent、retry 归类日志里的不稳定测试说法。一条日志只计入最先匹配的一组。不改失败类别，也不执行日志里的命令。

## 0.1.12

- 诊断结果增加 `runtime_signals`：识别内存耗尽（含退出码 137）和日志里的退出码。这是规则命中，不改原来的失败类别，也不执行日志里的命令。

## 0.1.11

- 诊断结果列出重复出现的错误行，按次数从多到少，默认最多 5 条。只出现一次的行、以及不是错误的重复行都不列出。密钥会先脱敏。日志里的命令仍然不会执行。

## 0.1.10

- 从 GitHub Actions 的 `##[group]` 和 Jenkins Pipeline 的 stage 里取出失败步骤名。Jenkins 日志仍然标成未支持，命令也不会执行。

## 0.1.9

- 镜像地址改为当前 GitHub 账号 `wangcheng-coder`。发布工作流用仓库所有者生成 `ghcr.io/${{ github.repository_owner }}/ai-devops-assistant`。
- `db_password`、`client_secret` 这类带前缀的赋值会脱敏。带 `col` 的 `::error` 注解仍能提取文件和行。

## 0.1.8

- 增加统一控制台，并可以打开一条已脱敏的诊断。

## 0.1.7

- 运行配置在设置了 Nacos 地址后从 Nacos 读取，不再把地址写进镜像。
- 镜像可以用 Docker 构建，并发布到 GHCR。

## 0.1.6

- 日志分类说明可以返回英文。密钥仍会脱敏。
- MCP 工具不执行日志中的命令。Spring AI 通过 `/mcp` 接入。

## 0.1.5

- 诊断历史可以按已有指纹和失败类别归并后从接口读出。归并不执行命令。

## 0.1.4

- 识别 GitHub Actions 的 error 标注。识别结果仍然不会执行日志里的命令。

## 0.1.3

- 从日志里的 error 标注读取文件和行。
- 相同失败指纹的历史可以归成一组，仍然只表示模式相同。

## 0.1.2

- 失败日志先脱敏，再去掉时间和提交号，生成可比较的指纹。
- 指纹本身不包含密钥。做法参考 FailureMemory 的失败指纹，没有自动拉取或重跑任务。

## 0.1.1

- 按失败类别和测试名关联历史记录，未知结果不写成根因。
- 生成修复任务时不改默认分支，也不执行日志命令。
- 没有 Token 时不拉取 Actions 日志，返回内容会去掉 Token。

## 0.1.0

- 建立 AI DevOps Assistant 的可运行 MVP 和测试。
- 补充产品、架构、开发和决策文档。
- 加入 GitHub Actions，只运行测试，不发布、不部署。
