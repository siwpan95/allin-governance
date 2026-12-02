# 配置演进条款：只增字段 + 标志门控

适用范围：四仓的 schema / 配置 / manifest / contract / registry 字段演进。  
借鉴 XJ380 `BOOT_CONFIG` 的“旧前缀 + 标志门控版本化尾巴”，**不借鉴**其
`BUILTIN_XHCI` 四信号 / 三求值时机 / 一死变量 / 两静默方向。

## 三条铁律

1. **只增字段，不改语义**：已有字段名、类型、默认值不得重写；需要新语义就加新字段。
2. **扩展靠标志门控**：新字段只在对应 flag 为真时被读取；flag 未置位时，旧消费者忽略新字段。
3. **三处配置互不别名、不回退、不迁移**：`/config`、`/etc`、`/system/config`
   式多层路径不得互相兜底；找不到就报缺，不静默读别处。

## 最小模板

```yaml
schema: <domain>/v1
# 旧字段保持不变
id: ...
# 新字段：只增，且由 flag 门控
features:
  task-orchestrator: true      # flag
task_ledger: .tasks/           # 仅 flag=true 时有效
```

消费者规则：

```text
if schema == expected and flag is true:
    read new_field
else:
    ignore new_field  # 不是回退，是显式忽略
```

## 关闭要可见

- 任何 `disabled: true` / `enabled: false` 必须在同一行或紧邻注释写明 `off_reason`。
- g14 preset 已强制 `disabled: true` 同行 `# off_reason:`。
- 关闭的功能不能长得像通过：返回明确的 `SKIP` / `blocked`，不能用默认值冒充成功。

## 禁止

- 一个概念拆成多个信号（编译宏 / 生成头 / shell 变量 / 运行时开关各读一次）。
- 两个时机求值（生成期烘进产物、运行期又读环境变量）。
- 用 `#ifndef` 给某个开关兜底、另一个开关却静默归 0。
- 把“旧配置能读新字段”当作可回退；只能当作显式忽略。
- 修改已有字段含义来“修 bug”；新增字段并让旧字段 retired。

## 与其他文档的关系

- 版本单源见 `docs/SPEC-007-四仓产品版本与BOM契约.md`（在 allin 仓）。
- 能力契约演进见 `agent/agent.contract.yml` 的 `agent-entry-contract/v1`。
- 本文件只定义演进纪律，不保存具体配置值。
