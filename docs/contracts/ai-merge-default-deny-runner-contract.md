# AI Merge Default-Deny Runner Contract

## Status

`partially verified locally`（2026-07-25）。本契约描述 AI Merge 候选验证的
无凭据 execution runner 边界；它不是 Kubernetes 集群、镜像、GitHub App 或
生产部署配置。

## Trust boundary

可信控制面只能把已绑定的 candidate、B/L/R、policy digest 和 **command ID**
交给 runner。runner 不接受 candidate、PR、模型输出或工作流事件提供的：

- 容器镜像、tag、环境变量、Secret、网络策略或挂载；
- 原始 shell 文本、原始 argv、相对宿主机路径或 GitHub/model 凭据；
- 资源上限、超时、输出预算或 runner 身份的覆盖值。

`ai_merge_platform.runner.RunnerCommandPolicy` 将 command ID 映射为受信
argv；`RunnerProfile` 只可引用其中一个 ID。两者都采用 exact-key schema，
未知字段、shell executable、可变镜像、Secret 或环境注入均必须拒绝。

## Required profile invariants

每个 execution profile 必须同时满足：

1. 镜像是内部受批准仓库的 `@sha256:<64 hex>` 不可变 digest；tag、`latest`
   和 placeholder 禁止进入激活配置。
2. 网络模式固定 `default-deny`；execution Pod 默认无 ingress/egress，候选
   代码不得访问 GitHub、模型网关、集群 API、云 metadata 或生产服务。
3. 无 Secret / 环境变量注入、无 GitHub token、模型 mTLS 材料或生产凭据。
4. 非特权、只读根文件系统、丢弃全部 Linux capabilities，Pod 必须保持
   `runAsNonRoot` 与 `RuntimeDefault` seccomp。
5. CPU、内存、PID、wall-clock timeout 和 combined stdout/stderr 输出上限均有
   受控上限；超时、超输出、非零退出或异常是失败，不可产生 success report。
6. command 在同一个 detached、临时 worktree 中执行，输出必须绑定 observed
   result tree；source repo、refs、index 与 objects 不可被 execution 修改。

本地 `verify.command` 与 `verify.worktree` 同样只继承最小系统环境，明确排除
宿主 `HOME`、代理、SSH agent、云/OIDC/Actions/GitHub 身份与 `GIT_*` 覆盖。
production execution Pod 仍必须以 emptyDir HOME/临时目录和 cgroup 级清理补强。

## Kubernetes safety skeleton

目标仓库的 `infra/ai-merge-runner/` 提供不可直接执行的基础资源：专用
namespace、token 自动挂载关闭的 ServiceAccount、全 namespace ingress/egress
default-deny NetworkPolicy、ResourceQuota/LimitRange 和 `suspend: true` 且空容器
的 Job。空 Job 预期被 API 拒绝；它是 activation gate，不是运行模板。

只有 SRE/security/repository owner 批准后，受管基础设施仓库中的 overlay 才可：

1. 添加唯一的签名/SBOM 已验证 digest-pinned runner container；
2. 证明 CNI 实际强制 NetworkPolicy，且 execution pool 无 host/docker socket、
   无云 metadata 或生产网络；
3. 通过 admission policy 强制 securityContext、资源限制、无 host mount 和
   `automountServiceAccountToken: false`；
4. 使用独立可信 preparation 阶段提供精确 Git objects 与离线依赖，绝不把其
   GitHub/模型凭据或网络权限共享给 execution；
5. 将有界结构化 receipt（digest、observed tree、check ID/status/reason、工具
   版本和输出摘要 digest）交给后续可信报告发布者。

## Verification

本地已验证：

```powershell
py -3.12 -m unittest tests.unit.test_runner_profile tests.unit.test_verify_command tests.unit.test_verify_worktree_environment tests.integration.test_verify_worktree tests.integration.test_verify_isolated_service -v
```

未验证：真实 Kubernetes API/CNI、镜像签名与 SBOM、admission policy、cgroup
对子孙进程的清理、离线依赖 preparation、runner 身份和任何外部网络策略。
这些未验证项出现时，AI Merge 必须 `abstain` 或将验证报告标记为 failure。
