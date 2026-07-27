# AI Merge 内部模型网关配置契约（v1）

## 状态与边界

状态：`verified locally / implementation contract`。本文件冻结 AI Merge v1 的**内部模型网关配置**输入、校验和审计边界，供后续 `ModelTransport` adapter 与配置验证测试共同实现。

它不包含真实 endpoint、token、证书、私钥、服务账号或生产配置，也不授权连接真实网关或变更生产环境。仓库中不得新增 token、`Authorization` 值、PEM 内容或可用的证书材料。

当前本地 `ProposalContext` 已包含 `provider_config_fingerprint`；本契约只定义该值应如何由可信配置得出，不能把它当成已部署网关的证据。真实网关 owner、信任根、部署系统和生产 allowlist 均为 `unknown`。

## 配置文件与顶层 schema

配置格式为 UTF-8 TOML，最大 `65_536` bytes，且只接受下列字段；未知字段、重复键、缺失字段或类型不匹配均拒绝。`schema_version` 必须为字符串 `"v1"`。顶层不得出现 token、password、authorization、API key、证书内容、私钥内容或任意其他认证字段。

| 字段 | TOML 类型 | v1 约束 |
| --- | --- | --- |
| `schema_version` | string | 必须等于 `v1`。 |
| `endpoint` | string | 必须是精确的 `https://<dns>/v1/chat/completions` URL；`<dns>` 为 DNS 主机名，且不得包含端口、userinfo、query、fragment 或额外路径段；必须与 `endpoint_allowlist` 的一个成员逐字相等。 |
| `endpoint_allowlist` | array of string | 非空、最多 16 项；每项均为上述精确 endpoint URL；不得使用通配符、CIDR、`http`、IP literal、重复项或重定向别名。 |
| `tls_mode` | string | 必须等于 `mtls`；不支持降级为单向 TLS 或明文。 |
| `service_identity` | string | 必须匹配 Kubernetes SPIFFE URI：`spiffe://<trust-domain>/ns/<namespace>/sa/<service-account>`；总长最多 256 UTF-8 bytes，三个占位段均非空且由部署平台验证，不能由请求、prompt 或仓库内容覆盖。 |
| `client_certificate_ref` | string | 非空、最多 512 UTF-8 bytes 的 `secret-ref://<authority>/<name>#<entry>` 外部证书引用；仅标识部署平台/密钥管理系统中的证书对象，不能是 PEM、文件路径或内联证书。 |
| `client_key_ref` | string | 非空、最多 512 UTF-8 bytes 的 `secret-ref://<authority>/<name>#<entry>` 外部私钥引用；仅标识不可导出私钥对象，不能是 PEM、文件路径或内联私钥。 |
| `request_schema` | string | 必须等于 `openai-chat-completions-v1`。 |
| `model_id` | string | 非空、最多 128 UTF-8 bytes 的已批准内部模型 ID；不得使用 `latest`、`default`、别名或浮动路由名。 |
| `model_version` | string | 非空、最多 128 UTF-8 bytes 的不可变模型发布版本/构建 ID；必须与受信控制面允许的 `model_id` 精确配对，禁止 `latest`、`*` 与范围表达式。 |
| `connect_timeout_seconds` | integer | `1..10`。 |
| `request_timeout_seconds` | integer | `1..60`，且必须大于或等于 `connect_timeout_seconds`。 |
| `max_request_bytes` | integer | `1..262_144`；按 UTF-8 HTTP request body 的实际字节数计，不按字符数计。 |
| `max_response_bytes` | integer | `1..1_048_576`；按解压后的完整 HTTP response body 实际字节数计。超限时不得截断后继续解析。 |
| `retention` | table | 必须存在，且只包含下表列出的五个字段。 |

### `[retention]` 子表

| 字段 | TOML 类型 | v1 约束 |
| --- | --- | --- |
| `request_retention` | string | 必须为 `zero`。 |
| `response_retention` | string | 必须为 `zero`。 |
| `raw_prompt_logging` | boolean | 必须为 `false`。 |
| `raw_response_logging` | boolean | 必须为 `false`。 |
| `audit_metadata_fields` | array of string | 仅可为下述 10 项 allowlist 的非空去重子集；不记录 prompt、response、patch、路径、提交消息、用户身份或任何原始证据。 |

`audit_metadata_fields` 允许值固定为：

```text
event_type
candidate_digest
config_fingerprint
model_id
model_version
request_digest
response_digest
status_code
latency_ms
error_code
```

布尔值为 `false` 只能声明本地 adapter 的行为；部署前还必须取得内部网关对请求与响应零持久化的可审计保证。无法证明上游网关、代理、APM 或日志管道符合该要求时，运行时必须 `abstain`，不得发送 prompt。

## endpoint、mTLS 与服务身份

1. loader 必须先校验 `endpoint` 和每个 allowlist 成员均严格匹配 `https://<dns>/v1/chat/completions`，再执行精确成员匹配；解析失败、DNS 结果、重定向目标或代理重写不得扩张 allowlist。
2. adapter 只可发起 `POST` 到已校验的 `endpoint`；禁用 HTTP 重定向。TLS 证书链、主机名和服务身份验证失败时立即失败，不得回退。
3. `tls_mode=mtls` 时，`service_identity`、`client_certificate_ref` 和 `client_key_ref` 都是必填。部署运行时从受信密钥管理/工作负载身份系统解析外部引用；解析结果只可在内存或硬件/代理边界使用，绝不能写回 TOML、日志、候选、审计元数据或异常文本。
4. 引用解析后必须确认客户端证书的身份与 `service_identity` 相符，并由受信配置确定网关服务端身份/信任根。证书过期、撤销、用途不匹配、私钥不可用或身份不匹配均 fail-closed。
5. v1 不接受 API key、Bearer token、basic auth、客户端可控代理、环境变量替换或本地路径加载作为认证替代方案。

## `openai-chat-completions-v1` 请求契约

`request_schema=openai-chat-completions-v1` 指 OpenAI Chat Completions 兼容的受限子集，而不是授权所有 OpenAI 参数。adapter 必须构造 JSON object，并用 `Content-Type: application/json` 和 `Accept: application/json` 发送：

```json
{
  "model": "<exact model_id>",
  "messages": [
    {"role": "system", "content": "<adapter-controlled instruction>"},
    {"role": "user", "content": "<ProposalContext-derived controlled prompt>"}
  ],
  "temperature": 0,
  "n": 1,
  "stream": false
}
```

- `model` 必须精确等于配置的 `model_id`；`model_version` 通过受信网关路由/请求绑定机制固定，不得由模型响应或调用者选择。
- `messages` 仅可来自 adapter 的固定指令和已通过 `ProposalContext` 验证的受控 prompt。不得接收仓库文本、PR 文本或调用者直接提供的额外 messages。
- 禁用 `tools`、`functions`、图像/音频输入、streaming、batch、seed 覆盖、用户自定义 headers 与任何未列出的请求字段。
- adapter 只接受一个 UTF-8 JSON object response，并按后续模型响应契约严格解析。重复 JSON、数组、空 body、压缩/解压后超预算、非 2xx、429、5xx、超时或响应 schema 异常全部映射为 `abstain`。

## 固定模型版本

每次调用必须将 `(model_id, model_version, request_schema, provider_config_fingerprint)` 与本次 `ProposalContext` 绑定并写入允许的审计元数据。运行时必须从受信控制面验证该精确配对仍被批准；任何版本漂移、网关返回的模型版本不匹配、不可验证的版本、别名解析或控制面不可用均不得产生 candidate。

模型升级应创建新的受信部署配置和新的预期 fingerprint，先在 shadow/replay 阶段验证，再由人工批准切换。不能通过修改同一版本标签或在运行时覆盖 `model_version` 升级。

## Canonical SHA-256 配置 fingerprint

`provider_config_fingerprint` 是如下配置数据的 SHA-256（小写 64 位十六进制）：

1. 以 UTF-8 解析 TOML 后，只保留本契约列出的字段；注释、空白、键的书写顺序和换行风格不参与计算。
2. 校验所有约束后，构造包含顶层字段和 `retention` 子表的 JSON object。object key 按 Unicode code point 升序排列；`endpoint_allowlist` 与 `audit_metadata_fields` 去重后按 Unicode code point 升序排列；其他值保持其规范类型。
3. 用 UTF-8 编码、无空格、无额外换行的 JSON serialization 计算 SHA-256。字符串不得进行 Unicode normalization；URL 必须已按 loader 的 URL 规范化规则转换后才参与计算。

fingerprint 覆盖 endpoint、allowlist、mTLS 模式、服务身份、外部引用标识、request schema、模型固定版本、预算和零持久化审计策略；它不覆盖外部证书/私钥的实际内容。

`expected fingerprint` **不得**由同一份不可信 TOML 提供或自证。它必须由独立的受信控制面或受信部署配置注入，并与 loader 计算值精确比较。缺失、格式错误或不相等时，禁止创建 transport、禁止网络请求并返回本地 `abstain`。

## TOML 加载与 fail-closed 行为

1. 本轮 `load_model_gateway_config` 只接收调用者提供的 UTF-8 TOML text/bytes，并拒绝超过 64 KiB、非 UTF-8、NUL 或解析失败内容；文件打开、符号链接/权限与部署完整性检查属于 Task 3.2 的受信 adapter，不得由仓库配置绕过。
2. 使用标准 TOML 解析器，拒绝重复键、未知键、未知 table、隐式类型转换和缺失必填值。不得支持 include、变量替换、环境变量展开或从仓库读取配置。
3. 在任何网络、证书引用解析、prompt 构造或模型调用之前完成 schema、allowlist、mTLS、预算、retention 与 expected fingerprint 校验。
4. 每次调用按实际序列化 body 复核 `max_request_bytes`；连接建立和整个 request 分别应用两个 timeout；在读取、解压或 JSON 解析前后复核 `max_response_bytes`。
5. 任何配置、外部引用、身份、TLS、HTTP、预算、response 或审计策略校验异常，都只产生带 allowlisted 元数据和稳定 reason code 的本地 `abstain`。不得降级、猜测默认值、改用另一 endpoint/model 或输出部分 candidate。

## 实现与验证边界

本契约已由 Task 3.2 的本地 `OpenAIChatCompletionsTransport` 使用：它只接受本契约的 fingerprint-matched config，构造固定 OpenAI Chat Completions JSON，并把 deployment-owned `MtlsHttpClient` 作为显式注入依赖。该 client 必须禁用重定向、执行 mTLS、验证服务端并返回最终 URL、TLS 状态和有界 response；adapter 会拒绝 429/5xx、重定向、TLS 未验证、压缩/超预算/非 UTF-8 body 与重复或不合法的 JSON envelope。

这不代表真实网关、证书管理、控制面注入或网络策略已经实现：仓库内没有任何真实 endpoint、证书、私钥或 token，也没有内置的 mTLS client。部署 owner 仍需提供符合上述接口的受信 client，并验证模型版本路由和零持久化承诺。

**验证状态：** `verified locally`：`tests.unit.test_model_gateway_config` 覆盖配置门禁；`tests.unit.test_model_transport` 用 fake mTLS client 覆盖固定请求、fingerprint、429/5xx/timeout/redirect/TLS、预算、JSON envelope 和 prompt 隔离。真实网关、部署配置、证书解析、模型版本回执和网络策略仍为 `unverified`。
