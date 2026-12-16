# Build Support

该聚合区域包含依赖管理和构建治理支持，不承载产品业务代码。

## 版本变量

Reactor 版本由根 `pom.xml` 的 `revision` 属性单点定义，全部模块 POM 通过 `${revision}` 引用：

```xml
<version>${revision}</version>
...
<properties>
    <revision>0.1.6-SNAPSHOT</revision>
</properties>
```

升级版本只修改该属性；临时构建或验证可用 `-Drevision=0.2.0` 覆盖。`install`/`deploy` 由
`flatten-maven-plugin`（`flattenMode=resolveCiFriendliesOnly`）把 `${revision}` 解析为具体版本后写入
模块目录下被 Git 忽略的 `.flattened-pom.xml`，再以该文件安装或部署，消费者不会读到 `${revision}`
字面量。

## Python 入口解析

`build-support/`、`dist-support/`、`scripts/` 与自动交付工具下的全部 `.ps1` / `.sh` 入口只做一件事：
把参数原样转交 `build-support/scripts/invoke-python.ps1` 或 `build-support/scripts/invoke-python.sh`。
解释器解析顺序固定为 `HAIFA_PYTHON_EXECUTABLE`、`python.exe`/`python3`、`py -3`（POSIX 为
`HAIFA_PYTHON_EXECUTABLE`、`python3`、`python`），参数不做改写，子进程退出码原样返回。

新增入口不得再复制这段查找逻辑；公共业务逻辑仍然只放在对应的 `.py` 中。

## 本地 SDK 版本化发布

向本地 Maven 仓库发布 SDK 统一使用 `scripts/publish-local-sdk.ps1`，禁止直接执行 `mvn install`：
- 主检出在 `dev` 分支上发布基线 `0.1.6-SNAPSHOT`；
- 各 `feat-*` worktree 自动发布到 `0.1.6-<worktree 目录名>-SNAPSHOT`；
- 发布过程核对所有公开 JAR/POM 的 SHA-256 和版本展开，并在 `io/haifa/haifa-agent-bom/<version>/haifa-sdk-publish-manifest.json` 写出发布清单。

## 分层 Maven 入口

本地开发使用 `build-support/scripts/invoke-haifa-maven.ps1` 或 `invoke-haifa-maven.sh`。入口不会改变 Maven
生命周期或吞掉退出码，只补充资源感知的默认线程数和一份脱敏 JSON 指标：

从运行中的 Coding Agent 终端启动构建时，入口会在 Maven 子进程中丢弃该产品导出的运行时变量
（`HAIFA_CONFIG`、`HAIFA_DATA_ROOT`、`HAIFA_LOG_DIR`、`HAIFA_SQLITE_DATABASE_PATH`、
`HAIFA_TRANSCRIPT_ROOT`），否则 CLI 配置测试会读到线上产品的路径与持久化模式而不是自身夹具；其余
`HAIFA_*` 变量（如 `HAIFA_PYTHON_EXECUTABLE`、`HAIFA_GO_EXECUTABLE`、`HAIFA_NODE_PTY_MODULE`）原样传递。

| 层级 | 默认线程 | 用途 | 是否 clean |
| --- | ---: | --- | --- |
| L0 | 1 | 静态预检、格式或编译边界 | 否 |
| L1 | 1 | 精确测试类及必要消费者编译 | 否 |
| L2 | 4 | 受影响产品完整测试 | 否 |
| L3 | 4 | 同一 Git SHA 的最终门禁 | 仅显式指定 |

常用命令按工作量选择层级，不要把所有 `test` 都当作 L1：

| 场景 | 推荐入口 | 原因 |
| --- | --- | --- |
| 单个测试类/Contract | L1，`-Dtest=...` | 串行、低资源、最短编辑反馈 |
| 一个模块及 `-am` 的完整测试 | L2 | 固定 T4，适合模块闭环 |
| 全仓增量 `test` | L2 | 固定 T4，避免裸 Wrapper 单线程串行 55 个项目 |
| Spotless | L0 | 串行且记录指标；格式任务不需要模块并发 |
| `ci-fast clean verify` | L3 | 最终同 SHA 门禁，固定 T4 |

普通 Surefire 运行默认排除类级 `@Tag("slow")` 与 `@Tag("architecture")`。日常 L1/L2 专注于快速单元测试与领域逻辑闭环。
当前慢测集合包含：
`PersonalAssistantRestartTest`、`PersonalAssistantWebFluxTest`、`SqliteRuntimeRecoveryTest`、
`LocalCodingAgentTest`、`LocalCodingProductAssemblyTest`、`ProjectPersistenceAssemblyTest`、
`RepositoryRevisionTest` 和 `ProcessTreeCleanupTest`；
它们不会进入 L1/L2 的普通测试、L3 `ci-fast` 或调用 `ci-fast` 的 Fast CI。
全仓 40 个 `*ArchitectureTest` 统一标记为 `@Tag("architecture")`，由 L3 `ci-fast` 门禁与 CI 自动放行全量校验，也可通过 `-Parchitecture-tests` 独立执行。
测试源码和断言全部保留，慢测使用 `slow-tests` Profile 显式运行：

```powershell
.\build-support\scripts\invoke-haifa-maven.ps1 --layer L2 '--' `
  -Pslow-tests test
```

```bash
./build-support/scripts/invoke-haifa-maven.sh --layer L2 -- \
  -Pslow-tests test
```

`dev` 的 Dev Nightly Live 首次失败后，若所有未通过的作业均未分配到托管运行器、未执行任何步骤，且 GitHub 明确标注运行器分配失败，工作流会在原提交上自动重跑这些作业一次。测试失败或人工取消时不自动重跑。

精确运行慢测或架构类时也必须添加对应 Profile（或显式覆盖 `-Dhaifa.surefire.excludedGroups=""`）；仅使用 `-Dtest=<Class>` 仍会被默认标签过滤。

Windows 下 Surefire/Failsafe 的 fork JVM 显式允许 manifest-only JAR 引用不同盘符上的绝对
classpath。该设置只进入测试 JVM，用于避免系统临时盘与 worktree 分盘时并行 fork 丢失 Reactor 类。

最终门禁按同一 Git SHA 聚合，而不是在一个命令中重复执行：

| Gate | Profile | 测试范围 | 前置条件 |
| --- | --- | --- | --- |
| Unit & Architecture | `ci-fast` | 非 slow 的 Unit、Contract、Architecture；Spotless | 无，必须先执行 |
| Slow Unit | `slow-tests` | 类级 `slow` 慢测集合 | 独立慢测入口，不属于日常门禁 |
| Architecture Only | `architecture-tests` | 全仓 40 个 ArchUnit 架构测试 | 独立架构验证入口 |
| Integration | `ci-integration-only` | Failsafe `*IT`、`*LiveIT`、`*E2E` | 同一 SHA 的 Unit PASS |
| Artifact | `release-artifacts` | 编译、打包、Source、Javadoc、制品 smoke | 同一 SHA 的 Unit PASS |

`ci-integration` 继续保留给独立或旧调用方，语义仍是 Unit + Integration。`integration-only` 和
`release-artifacts` 不能脱离同 SHA 聚合门禁单独证明交付完成。

## 提交作者门禁

`.github/workflows/commit-authorship-gate.yml` 在目标为 `dev`、`main` 的 `pull_request`、`merge_group` 和手工
触发上运行 `Commit authorship gate`，由 `scripts/check_commit_authors.py` 拒绝作者、提交者或归属 trailer
（`Co-authored-by`、`Co-developed-by`、`Authored-by`）命中 `cursoragent`、`cursor-agent`、`cursor[bot]`、
`copilot`、`claude`
的提交。合并提交被排除，因此 GitHub 生成的 PR 与 merge group 合成提交不会命中。提交范围取 PR 基线与头、
merge group 的 `base_sha`/`head_sha`；无法解析基线时 fail-closed，以退出码 2 失败。

本地按同一条规则复跑：

```powershell
python .\build-support\scripts\check_commit_authors.py --range origin/dev..HEAD
```

```bash
python ./build-support/scripts/check_commit_authors.py --range origin/dev..HEAD
```

要让它真正阻断合并，需在 `dev`/`main` 的 ruleset 中把该 job 名加入 `required_status_checks`；job 改名会让
规则失配并长期阻塞合并。Git 的作者与提交者字段由客户端自填、可在推送前改写，所以该门禁只做归属卫生，
不构成安全边界。

## Spotless 与包装脚本调用方式

新写或大改文件后，先在本模块执行 `spotless:apply`，再用入口执行 `spotless:check`。`spotless:check` 只在格式
已干净时返回 0；直接对它排障会把"格式未整理"误读成"构建配置错误"。

```powershell
# 1) 先整理受影响模块的格式
.\mvnw.cmd -o -q -pl :haifa-agent-cli,:haifa-agent-coding-terminal spotless:apply

# 2) 再用入口校验（作为原生 PowerShell 调用，不要套外层 cmd /c）
.\build-support\scripts\invoke-haifa-maven.ps1 --layer L1 -- `
  -pl :haifa-agent-cli -pl :haifa-agent-coding-terminal spotless:check
```

两个已知坑：

- **不要在 `cmd /c` 里套 `invoke-haifa-maven.ps1` 并重定向输出。** 该入口本身由 PowerShell 脚本转调 Python；
  再嵌一层 `cmd /c ".\build-support\scripts\invoke-haifa-maven.ps1 ... > log 2>&1"` 会挂起直到外层超时，看起来
  像 Spotless 超时，实际与 Spotless 无关。直接调用 `mvnw.cmd`，或按上面的原生 PowerShell 写法执行。
- **格式违规是独立分类。** 入口把 Maven 结果写入 `HAIFA_MAVEN_RESULT`，Spotless 违规现在输出
  `FORMAT_FAILURE`，不再落到容易误解的 `BUILD_CONFIGURATION_FAILURE`。看到该分类就执行 `spotless:apply`，
  不要按配置问题排查。

## 只读影响范围建议

`scripts/suggest_maven_scope.py` 读取当前 worktree（含未跟踪文件）与 `HEAD` 的 Git diff，并从 Maven
POM 构建内部依赖/消费者图，输出直接模块、上游编译依赖、下游消费者、高风险扩大原因和 L1/L2
建议命令：

```powershell
python .\build-support\scripts\suggest_maven_scope.py --pretty
python .\build-support\scripts\suggest_maven_scope.py --base HEAD~1 --head HEAD --pretty
```

输出固定标记 `advisoryOnly=true`。根 POM/Wrapper/Workflow、公共 API、Core/Runtime、SQLite、安全、
Architecture/Contract 或测试选择变化会保守扩大到全量最终门禁。脚本不执行 Maven、不修改文件、
不自动跳过同 SHA 的最终 Gate；独立 `docs/`、`test-config/` 仓库不会进入根仓模块图。

Windows 示例：

```powershell
.\build-support\scripts\invoke-haifa-maven.ps1 --layer L1 -- `
  -pl :haifa-agent-personal-assistant-server -am `
  '-Dtest=MissionDispatcherTest,SqliteMissionStoreTest' `
  '-Dsurefire.failIfNoSpecifiedTests=false' test

.\build-support\scripts\invoke-haifa-maven.ps1 --layer L2 -- `
  -pl :haifa-agent-personal-assistant-server -am test
```

Unix 示例：

```bash
./build-support/scripts/invoke-haifa-maven.sh --layer L1 -- \
  -pl :haifa-agent-runtime-core -am \
  -Dtest=RuntimeCoreTest -Dsurefire.failIfNoSpecifiedTests=false test
```

指标默认写入被 Git 忽略的 `local-tmp/maven-build-metrics/`。默认不保留 Maven 原始日志；只有显式
`-KeepLog`/`--keep-log` 才保留。参数中疑似 Key、Token、Password、Secret 或 Credential 的值会被脱敏。
分类明确区分测试失败、编译失败、构建配置失败、外层超时、宿主 OOM、睡眠污染和取消。

Maven 输出默认只排入临时 UTF-8 日志，不向控制台持续回放，避免有界 AI/CI 输出采集器或非 UTF-8
Windows 控制台阻塞 Surefire。只有交互终端会持续消费全部输出时才使用 PowerShell `-StreamOutput`
或 Python/Shell `--stream-output`。调用方外层进程超时必须长于 `-TimeoutSeconds`；超时分类和精确
进程树清理由包装器负责。

汇总最近样本：

```powershell
.\build-support\scripts\summarize-maven-build.ps1 --layer L1 --limit 20
```

```bash
./build-support/scripts/summarize-maven-build.sh --layer L1 --limit 20
```

性能比较必须绑定相同 Git SHA、dirty 状态、JDK、OS、Profile 和 clean/incremental 条件。睡眠污染样本
保留原始墙钟，但不进入 P50/P95。

## Java Language Server 开关

在本地 Maven 构建需要独占各模块 `target/` 输出目录时，可以暂停当前工作区由 Red Hat Java 扩展启动的
Eclipse JDT Language Server。控制器只匹配当前 VS Code 工作区对应的 JDT LS，不会操作 Maven、Surefire
或应用 Java 进程；Windows 使用进程挂起/恢复，macOS 与 Linux 使用 `SIGSTOP`/`SIGCONT`。

Windows PowerShell：

```powershell
.\build-support\scripts\set-java-language-server.ps1 status
.\build-support\scripts\set-java-language-server.ps1 stop
.\build-support\scripts\set-java-language-server.ps1 start
.\build-support\scripts\set-java-language-server.ps1 status --workspace D:\workspace\haifa-agent --verbose
```

macOS / Linux：

```bash
./build-support/scripts/set-java-language-server.sh status
./build-support/scripts/set-java-language-server.sh stop
./build-support/scripts/set-java-language-server.sh start
```

公共控制逻辑位于 `scripts/java_language_server.py`，只依赖 Python 3 标准库。暂停状态写入被 Git 忽略的
`local-tmp/java-language-server-control.json`；重复执行 `stop`/`start` 是幂等的。PowerShell 与 Shell
入口使用相同的小写位置动作和 `--kebab-case` 长参数。

## 代码库统计

`scripts/codebase_stats.py` 提供只读的代码库规模统计，PowerShell 与 Shell 入口原样透传参数：

```powershell
.\build-support\scripts\codebase-stats.ps1
.\build-support\scripts\codebase-stats.ps1 modules
.\build-support\scripts\codebase-stats.ps1 scripts --script-dirs build-support/scripts scripts
.\build-support\scripts\codebase-stats.ps1 docs
```

```bash
./build-support/scripts/codebase-stats.sh
./build-support/scripts/codebase-stats.sh modules
./build-support/scripts/codebase-stats.sh docs
```

动作均为小写位置参数：`stats`（默认，输出全部三部分）、`modules`、`scripts`、`docs`。默认统计：

- Maven 模块总数：从根 POM 沿 `<modules>` 递归发现全部模块（含聚合模块），并分别输出每个模块
  `src/main` 与 `src/test` 的文件数和行数；
- 脚本目录 `build-support/scripts`、`scripts`、`test-config/scripts` 中 `.py`/`.sh`/`.ps1`
  的文件数与行数（可多次传 `--script-dirs` 覆盖默认目录）；
- `docs/` 的 Markdown 按根目录与一级子目录分组统计文件数、总行数与平均行数。

行数按换行符统计；递归扫描跳过 `.git`、`node_modules`、`target`、`__pycache__` 等生成/依赖目录。
脚本不修改任何文件，仅读取 POM 与源码做统计。

## 本地工作区约定

`local-tmp/` 是被 `.gitignore` 全量忽略的本机工作区，承载构建指标、真实环境运行目录、验收证据和一次性
产物。它不参与版本控制，所以新文件只能进下面登记的槽位，不在仓库根或 `local-tmp` 根目录随意新建目录。

### 脚本与构建写入的固定槽位

这些路径由代码写死，改名必须同步修改脚本、POM 与测试：

| 路径 | 写入方 |
| --- | --- |
| `local-tmp/maven-build-metrics/` | `build-support/scripts/haifa_build_metrics.py`、`summarize_maven_build.py` |
| `local-tmp/spotless-cache/` | 根 `pom.xml` 的 Spotless `indexFile` |
| `local-tmp/java-language-server-control.json` | `build-support/scripts/java_language_server.py` |
| `local-tmp/personal-assistant-real/` | `scripts/real_environment.py` |
| `local-tmp/autonomous-delivery-ladder/` | `haifa-agent-testing/haifa-agent-autonomous-delivery/tools/ladder_usage.py`、`run_ladder.py` |
| `local-tmp/autonomous-delivery-assets/` | 同一 `run_ladder.py`（资产缓存，可重建） |
| `local-tmp/artifacts/ca-update-<stamp>/` | `scripts/refresh-ca/update_coding_agent.py` |

### 人工与智能体创建的入驻槽位

| 槽位 | 放什么 | 保留规则 |
| --- | --- | --- |
| `local-tmp/work/<slug>-<YYYYMMDD>/` | 在办任务的中间产物、临时诊断件、一次性脚本 | 结案前移入 `archive/`；超过 30 天未改动视为可删 |
| `local-tmp/evidence/<kind>-<id>-<YYYYMMDD>/` | 绑定到具体 PR、验收或审计的验证证据 | PR 合并或验收结束后整体移入 `archive/<YYYY-MM>/` |
| `local-tmp/artifacts/<name>-<YYYYMMDD>/` | 可重建的分发包、基线 JAR/ZIP、runtime db | 只允许存在最新 1 份，生成新的一份时删旧的 |
| `local-tmp/reference/<repo>-<YYYYMMDD>/` | 可重新获取的第三方克隆、上游快照 | 目录内写 `.source` 记录 URL 与 commit；用完即删 |
| `local-tmp/archive/<YYYY-MM>/` | 已结案证据，只读 | 只移动不删除，不回迁 |

判定归属只问一个问题：这份东西能不能重建。能重建 → `artifacts/` 且只留一份；不能重建且能证明某个结论
→ `evidence/`；只是过程垃圾 → `work/` 且到期删除。

### 禁止事项

1. 不在仓库根或 `local-tmp` 根目录新建临时文件；`*.log`、崩溃日志与诊断件进 `work/` 或系统临时目录。
2. 不保存整仓或整个 worktree 的副本；需要引用某次运行，用 commit SHA 加最小证据。
3. 同一份分发包不重复保存多份。
4. 凭据、token、`.env` 不进入 `local-tmp`，保存到仓库外的凭据目录。
5. 不移动上文登记的固定槽位，除非同步修改脚本、POM 与测试。

每月底，或 `local-tmp` 超过 500 MB 时按上述规则整理一次，并在 `local-tmp/cleanup-<YYYY-MM-DD>.md`
记录删除依据与剩余项。
