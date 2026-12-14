# 变更记录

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
