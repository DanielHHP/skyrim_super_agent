import { useEffect, useState, type FormEvent } from "react";

import {
  ApiError,
  createCostModel,
  createCostPrice,
  getCostSettings,
  getCostUsage,
  getMyCostQuota,
  listAdminQuotas,
  listCostAudit,
  listCostModels,
  listCostReservations,
  listCostRules,
  resolveCostReservation,
  setAdminQuota,
  updateCostModel,
  updateCostRule,
  updateCostSettings,
  type CostAuditEvent,
  type CostModel,
  type CostQuota,
  type CostReservation,
  type CostRule,
  type CostSettings,
  type CostUsageSummary,
} from "./api";

const TASK_TYPES = [
  "chat",
  "task_generic",
  "task_coding",
  "task_content",
  "inbox_analysis",
  "inbox_advancement",
];
const TIERS = ["economy", "standard", "high"] as const;
type Tier = (typeof TIERS)[number];

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    return `${error.message}（${error.code}）`;
  }
  return error instanceof Error ? error.message : "请求失败";
}

function token(value: number | null | undefined): string {
  return value === null || value === undefined
    ? "未知"
    : new Intl.NumberFormat("zh-CN").format(value);
}

function statusLabel(status: string): string {
  return (
    {
      reserved: "预留中",
      settled: "已结算",
      unknown: "用量未知",
      released: "已释放",
      complete: "完整",
      partial: "部分未知",
    }[status] || status
  );
}

export default function CostAuditPage({ isAdmin }: { isAdmin: boolean }) {
  const [quota, setQuota] = useState<CostQuota | null>(null);
  const [usage, setUsage] = useState<CostUsageSummary | null>(null);
  const [settings, setSettings] = useState<CostSettings | null>(null);
  const [models, setModels] = useState<CostModel[]>([]);
  const [rules, setRules] = useState<CostRule[]>([]);
  const [quotas, setQuotas] = useState<CostQuota[]>([]);
  const [reservations, setReservations] = useState<CostReservation[]>([]);
  const [audit, setAudit] = useState<CostAuditEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [modelForm, setModelForm] = useState({
    cli_id: "mock",
    model_id: "",
    tier: "standard" as Tier,
    admin_order: 300,
  });
  const [priceTarget, setPriceTarget] = useState("");
  const [priceForm, setPriceForm] = useState({
    currency: "CNY",
    input_price: "0",
    output_price: "0",
    unit_tokens: 1000000,
    version: "",
    source: "admin",
    effective_at: new Date().toISOString().slice(0, 16),
  });
  const [resolution, setResolution] = useState({
    reservation_id: "",
    final_tokens: "",
    evidence: "",
  });

  async function refresh() {
    const [ownQuota, ownUsage] = await Promise.all([
      getMyCostQuota(),
      getCostUsage({ group_by: "run_kind" }),
    ]);
    setQuota(ownQuota);
    setUsage(ownUsage);
    if (!isAdmin) return;
    const [nextSettings, nextModels, nextRules, nextQuotas, items, events] =
      await Promise.all([
        getCostSettings(),
        listCostModels(),
        listCostRules(),
        listAdminQuotas(),
        listCostReservations(),
        listCostAudit(),
      ]);
    setSettings(nextSettings);
    setModels(nextModels);
    setRules(nextRules);
    setQuotas(nextQuotas);
    setReservations(items);
    setAudit(events);
    if (!priceTarget && nextModels[0]) {
      setPriceTarget(nextModels[0].candidate_id);
    }
  }

  useEffect(() => {
    let active = true;
    setLoading(true);
    refresh()
      .catch((error) => {
        if (active) setNotice(`读取失败：${errorText(error)}`);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [isAdmin]);

  async function run(action: () => Promise<unknown>, success: string) {
    if (saving) return;
    setSaving(true);
    setNotice(null);
    try {
      await action();
      await refresh();
      setNotice(success);
    } catch (error) {
      setNotice(`操作失败：${errorText(error)}`);
    } finally {
      setSaving(false);
    }
  }

  async function saveSettings(event: FormEvent) {
    event.preventDefault();
    if (!settings) return;
    await run(
      () =>
        updateCostSettings({
          timezone: settings.timezone,
          unlimited_monthly_tokens: settings.unlimited_monthly_tokens,
          monthly_token_limit: settings.monthly_token_limit,
          reserve_tokens: settings.reserve_tokens,
          expected_version: settings.version,
        }),
      "公司与默认配额已保存；新运行使用新版本，历史消耗未被清除。",
    );
  }

  async function createModel(event: FormEvent) {
    event.preventDefault();
    await run(
      () =>
        createCostModel({
          ...modelForm,
          supported_task_types: TASK_TYPES,
          supported_environments: [],
          enabled: true,
        }),
      "候选模型已创建；本地配置有效不代表厂商线上可用。",
    );
  }

  async function savePrice(event: FormEvent) {
    event.preventDefault();
    if (!priceTarget) return;
    await run(
      () =>
        createCostPrice(priceTarget, {
          ...priceForm,
          effective_at: new Date(priceForm.effective_at).toISOString(),
          billing_semantics: {
            input: "normalized_non_cached_input",
            output: "non_reasoning_output_only",
            cache_read: "separate",
            cache_write: "separate",
          },
        }),
      "价格版本已新增；旧版本和历史运行快照保持不变。",
    );
  }

  async function saveRule(rule: CostRule, tier: Tier) {
    await run(
      () =>
        updateCostRule(rule.task_type, {
          default_tier: tier,
          allowed_tiers:
            tier === "economy"
              ? ["economy", "standard", "high"]
              : tier === "standard"
                ? ["standard", "high"]
                : ["high"],
          default_chat_candidate_id: rule.default_chat_candidate_id,
          allow_user_model_selection: rule.allow_user_model_selection,
          expected_version: Number(rule.rule_version.split("-v").at(-1)),
        }),
      `规则 ${rule.task_type} 已更新。`,
    );
  }

  async function saveQuota(item: CostQuota, unlimited: boolean) {
    const raw = window.prompt(
      unlimited ? "输入确认文字 unlimited" : "输入本月 Token 额度",
      unlimited ? "unlimited" : String(item.limit_tokens || 0),
    );
    if (raw === null) return;
    if (unlimited && raw.trim() !== "unlimited") return;
    const limit = unlimited ? null : Number(raw);
    if (!unlimited && (!Number.isInteger(limit) || (limit || 0) < 0)) {
      setNotice("额度必须是非负整数。");
      return;
    }
    await run(
      () =>
        setAdminQuota(item.user_id, {
          unlimited,
          limit_tokens: limit,
          expected_version: item.version,
        }),
      "员工月度额度已更新。",
    );
  }

  async function reconcile(action: "settle" | "release") {
    const item = reservations.find(
      (row) => row.reservation_id === resolution.reservation_id,
    );
    if (!item) {
      setNotice("请先选择待核对的预留。");
      return;
    }
    const finalTokens =
      action === "settle" ? Number(resolution.final_tokens) : null;
    if (
      action === "settle" &&
      (!Number.isInteger(finalTokens) || (finalTokens || 0) < 0)
    ) {
      setNotice("结算必须填写非负整数 Token 总量。");
      return;
    }
    await run(
      () =>
        resolveCostReservation(item.reservation_id, {
          action,
          final_tokens: finalTokens,
          evidence: resolution.evidence,
          idempotency_key: `manual-${item.reservation_id}-${Date.now()}`,
          expected_version: item.reservation_version,
        }),
      action === "settle"
        ? "人工有据用量已结算。"
        : "已在有证据确认未调用后释放预留。",
    );
  }

  return (
    <div className="page-shell cost-page">
      <header className="page-heading">
        <div>
          <span className="eyebrow">COST CONTROL</span>
          <h1>成本与审计</h1>
          <p>
            Token 是本课额度单位；费用按价格快照估算。未知值保持未知，
            Mock 用量明确标记为测试数据。
          </p>
        </div>
        {quota?.period_start && (
          <span className="local-chip">
            {new Date(quota.period_start).toLocaleDateString("zh-CN")}–
            {new Date(quota.period_end).toLocaleDateString("zh-CN")}
          </span>
        )}
      </header>

      {notice && (
        <div className="chat-notice" role="status">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice(null)}>
            关闭
          </button>
        </div>
      )}

      {loading && <p className="side-empty">正在读取账期与用量…</p>}

      {quota && (
        <section className="cost-stat-grid" aria-label="我的月度 token 额度">
          <article className="page-card cost-stat">
            <span>本月额度</span>
            <strong>
              {quota.unlimited ? "不限量" : token(quota.limit_tokens)}
            </strong>
            <small>{quota.timezone}</small>
          </article>
          <article className="page-card cost-stat">
            <span>已结算</span>
            <strong>{token(quota.settled_tokens)}</strong>
            <small>完整可信用量</small>
          </article>
          <article className="page-card cost-stat">
            <span>预留中</span>
            <strong>{token(quota.reserved_tokens)}</strong>
            <small>{quota.unsettled_count} 个运行待结算</small>
          </article>
          <article className="page-card cost-stat">
            <span>未知 / 超额</span>
            <strong>{quota.unknown_count}</strong>
            <small>{quota.over_limit ? "已超额" : "未超额"}</small>
          </article>
        </section>
      )}

      <section className="page-card">
        <div className="section-heading">
          <div>
            <span className="eyebrow">USAGE</span>
            <h2>我的用量归因</h2>
          </div>
          <span>近 30 天 · 不跨币种合并</span>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>运行类型</th>
                <th>记录数</th>
                <th>已知 Token</th>
                <th>Token 完整度</th>
                <th>估算费用</th>
                <th>来源</th>
              </tr>
            </thead>
            <tbody>
              {(usage?.entries || []).map((item) => (
                <tr key={item.group}>
                  <td>{item.group}</td>
                  <td>{item.record_count}</td>
                  <td>{token(item.known_token_subtotal)}</td>
                  <td>{statusLabel(item.token_status)}</td>
                  <td>
                    {Object.entries(item.estimated_cost_by_currency).length
                      ? Object.entries(item.estimated_cost_by_currency)
                          .map(([currency, amount]) => `${currency} ${amount}`)
                          .join(" · ")
                      : "未知"}
                  </td>
                  <td>
                    {item.is_mock
                      ? "Mock 测试数据"
                      : item.mock_count
                        ? `Mock ${item.mock_count} · 非 Mock ${item.non_mock_count || 0}`
                        : "CLI 报告"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!usage?.entries.length && (
          <p className="side-empty">当前时间范围内没有可见用量。</p>
        )}
      </section>

      {isAdmin && settings && (
        <>
          <section className="page-card">
            <div className="section-heading">
              <div>
                <span className="eyebrow">COMPANY POLICY</span>
                <h2>默认额度与预留</h2>
              </div>
              <span>修订 {settings.version}</span>
            </div>
            <form className="form-grid form-grid--inline" onSubmit={saveSettings}>
              <label>
                <span>IANA 时区</span>
                <input
                  value={settings.timezone}
                  onChange={(event) =>
                    setSettings({ ...settings, timezone: event.target.value })
                  }
                />
              </label>
              <label>
                <span>月份模式</span>
                <select
                  value={settings.unlimited_monthly_tokens ? "unlimited" : "finite"}
                  onChange={(event) =>
                    setSettings({
                      ...settings,
                      unlimited_monthly_tokens: event.target.value === "unlimited",
                    })
                  }
                >
                  <option value="unlimited">不限量</option>
                  <option value="finite">有限额度</option>
                </select>
              </label>
              <label>
                <span>默认月额度</span>
                <input
                  type="number"
                  min={0}
                  disabled={settings.unlimited_monthly_tokens}
                  value={settings.monthly_token_limit ?? 0}
                  onChange={(event) =>
                    setSettings({
                      ...settings,
                      monthly_token_limit: Number(event.target.value),
                    })
                  }
                />
              </label>
              {(
                Object.entries(settings.reserve_tokens) as Array<
                  [keyof CostSettings["reserve_tokens"], number]
                >
              ).map(([key, value]) => (
                <label key={key}>
                  <span>{key} 预留</span>
                  <input
                    type="number"
                    min={1}
                    value={value}
                    onChange={(event) =>
                      setSettings({
                        ...settings,
                        reserve_tokens: {
                          ...settings.reserve_tokens,
                          [key]: Number(event.target.value),
                        },
                      })
                    }
                  />
                </label>
              ))}
              <button className="button button--primary" disabled={saving}>
                保存公司策略
              </button>
            </form>
            <p className="cost-footnote">
              预留是准入检查值，不是模型硬上限。实际用量可超过预留，随后拒绝新运行。
            </p>
          </section>

          <section className="page-card">
            <div className="section-heading">
              <div>
                <span className="eyebrow">MODELS</span>
                <h2>候选模型与价格版本</h2>
              </div>
              <span>{models.length} 个候选</span>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>CLI / 模型</th>
                    <th>档位 / 顺序</th>
                    <th>兼容检查</th>
                    <th>价格</th>
                    <th>状态</th>
                  </tr>
                </thead>
                <tbody>
                  {models.map((item) => (
                    <tr key={item.candidate_id}>
                      <td>
                        {item.cli_id} / {item.model_id}
                      </td>
                      <td>
                        {item.tier} · {item.admin_order}
                      </td>
                      <td>
                        {item.adapter_registered && item.adapter_supports_model
                          ? "本地适配器可接受模型参数"
                          : "不可执行"}
                      </td>
                      <td>
                        {item.prices[0]
                          ? `${item.prices[0].currency} ${item.prices[0].input_price}/${item.prices[0].output_price} per ${item.prices[0].unit_tokens}`
                          : "价格未知"}
                      </td>
                      <td>
                        <button
                          className="button button--ghost button--small"
                          type="button"
                          disabled={saving}
                          onClick={() =>
                            void run(
                              () =>
                                updateCostModel(item.candidate_id, {
                                  expected_revision: item.revision,
                                  enabled: !item.enabled,
                                }),
                              item.enabled ? "候选已停用。" : "候选已启用。",
                            )
                          }
                        >
                          {item.enabled ? "停用" : "启用"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="cost-form-split">
              <form className="form-grid" onSubmit={createModel}>
                <h3>新增候选</h3>
                <label>
                  <span>已注册 CLI</span>
                  <input
                    value={modelForm.cli_id}
                    onChange={(event) =>
                      setModelForm({ ...modelForm, cli_id: event.target.value })
                    }
                  />
                </label>
                <label>
                  <span>模型标识</span>
                  <input
                    required
                    value={modelForm.model_id}
                    onChange={(event) =>
                      setModelForm({ ...modelForm, model_id: event.target.value })
                    }
                  />
                </label>
                <label>
                  <span>档位</span>
                  <select
                    value={modelForm.tier}
                    onChange={(event) =>
                      setModelForm({
                        ...modelForm,
                        tier: event.target.value as Tier,
                      })
                    }
                  >
                    {TIERS.map((tier) => (
                      <option key={tier}>{tier}</option>
                    ))}
                  </select>
                </label>
                <button className="button button--primary" disabled={saving}>
                  创建候选
                </button>
              </form>

              <form className="form-grid" onSubmit={savePrice}>
                <h3>新增价格版本</h3>
                <label>
                  <span>候选</span>
                  <select
                    value={priceTarget}
                    onChange={(event) => setPriceTarget(event.target.value)}
                  >
                    {models.map((item) => (
                      <option key={item.candidate_id} value={item.candidate_id}>
                        {item.cli_id}/{item.model_id}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  <span>币种</span>
                  <input
                    value={priceForm.currency}
                    onChange={(event) =>
                      setPriceForm({ ...priceForm, currency: event.target.value })
                    }
                  />
                </label>
                <label>
                  <span>输入 / 输出单价</span>
                  <div className="cost-inline-fields">
                    <input
                      value={priceForm.input_price}
                      onChange={(event) =>
                        setPriceForm({
                          ...priceForm,
                          input_price: event.target.value,
                        })
                      }
                    />
                    <input
                      value={priceForm.output_price}
                      onChange={(event) =>
                        setPriceForm({
                          ...priceForm,
                          output_price: event.target.value,
                        })
                      }
                    />
                  </div>
                </label>
                <label>
                  <span>版本 / 生效时间</span>
                  <div className="cost-inline-fields">
                    <input
                      required
                      value={priceForm.version}
                      onChange={(event) =>
                        setPriceForm({ ...priceForm, version: event.target.value })
                      }
                    />
                    <input
                      type="datetime-local"
                      value={priceForm.effective_at}
                      onChange={(event) =>
                        setPriceForm({
                          ...priceForm,
                          effective_at: event.target.value,
                        })
                      }
                    />
                  </div>
                </label>
                <button className="button button--primary" disabled={saving}>
                  追加价格版本
                </button>
              </form>
            </div>
          </section>

          <section className="page-card">
            <div className="section-heading">
              <div>
                <span className="eyebrow">ROUTING</span>
                <h2>规则路由</h2>
              </div>
              <span>按管理员排序，不按价格猜测能力</span>
            </div>
            <div className="cost-rule-grid">
              {rules.map((rule) => (
                <article className="cost-rule-card" key={rule.rule_id}>
                  <strong>{rule.task_type}</strong>
                  <small>
                    允许 {rule.allowed_tiers.join(" / ")} · {rule.rule_version}
                  </small>
                  <div className="inline-controls">
                    <select
                      value={rule.default_tier}
                      onChange={(event) =>
                        void saveRule(rule, event.target.value as Tier)
                      }
                    >
                      {TIERS.map((tier) => (
                        <option key={tier}>{tier}</option>
                      ))}
                    </select>
                  </div>
                </article>
              ))}
            </div>
          </section>

          <section className="page-card">
            <div className="section-heading">
              <div>
                <span className="eyebrow">QUOTAS</span>
                <h2>员工月度额度</h2>
              </div>
              <span>{quotas.length} 位员工</span>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>员工 ID</th>
                    <th>额度</th>
                    <th>已结算 / 预留</th>
                    <th>未知 / 超额</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {quotas.map((item) => (
                    <tr key={`${item.user_id}:${item.period_id}`}>
                      <td>{item.user_id}</td>
                      <td>{item.unlimited ? "不限量" : token(item.limit_tokens)}</td>
                      <td>
                        {token(item.settled_tokens)} / {token(item.reserved_tokens)}
                      </td>
                      <td>
                        {item.unknown_count} / {item.over_limit ? "是" : "否"}
                      </td>
                      <td className="cost-actions">
                        <button
                          className="button button--ghost button--small"
                          type="button"
                          onClick={() => void saveQuota(item, false)}
                        >
                          设有限额度
                        </button>
                        <button
                          className="button button--ghost button--small"
                          type="button"
                          onClick={() => void saveQuota(item, true)}
                        >
                          设为不限量
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="page-card">
            <div className="section-heading">
              <div>
                <span className="eyebrow">RECONCILIATION</span>
                <h2>异常核对与结算</h2>
              </div>
              <span>未知预留不会自动释放</span>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>运行</th>
                    <th>预留 / 最终</th>
                    <th>状态</th>
                    <th>原因</th>
                  </tr>
                </thead>
                <tbody>
                  {reservations
                    .filter((item) => ["reserved", "unknown"].includes(item.status))
                    .map((item) => (
                      <tr key={item.reservation_id}>
                        <td>
                          <button
                            className="link-button"
                            type="button"
                            onClick={() =>
                              setResolution({
                                reservation_id: item.reservation_id,
                                final_tokens: item.final_tokens?.toString() || "",
                                evidence: item.evidence_summary || "",
                              })
                            }
                          >
                            {item.run_kind} · {item.platform_run_id}
                          </button>
                        </td>
                        <td>
                          {token(item.reserved_tokens)} / {token(item.final_tokens)}
                        </td>
                        <td>{statusLabel(item.status)}</td>
                        <td>{item.unknown_reason || "待终态"}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
            <div className="form-grid form-grid--inline">
              <label>
                <span>预留 ID</span>
                <input
                  value={resolution.reservation_id}
                  onChange={(event) =>
                    setResolution({
                      ...resolution,
                      reservation_id: event.target.value,
                    })
                  }
                />
              </label>
              <label>
                <span>最终 Token</span>
                <input
                  type="number"
                  min={0}
                  value={resolution.final_tokens}
                  onChange={(event) =>
                    setResolution({
                      ...resolution,
                      final_tokens: event.target.value,
                    })
                  }
                />
              </label>
              <label>
                <span>依据摘要（必填）</span>
                <input
                  value={resolution.evidence}
                  onChange={(event) =>
                    setResolution({
                      ...resolution,
                      evidence: event.target.value,
                    })
                  }
                />
              </label>
              <button
                className="button button--primary"
                type="button"
                onClick={() => void reconcile("settle")}
              >
                有据结算
              </button>
              <button
                className="button button--ghost"
                type="button"
                onClick={() => void reconcile("release")}
              >
                确认未调用并释放
              </button>
            </div>
          </section>

          <section className="page-card">
            <div className="section-heading">
              <div>
                <span className="eyebrow">AUDIT</span>
                <h2>脱敏操作审计</h2>
              </div>
              <span>只读摘要 · 不复制完整提示词</span>
            </div>
            <div className="cost-audit-list">
              {audit.map((item) => (
                <article key={item.audit_id}>
                  <div>
                    <strong>{item.action}</strong>
                    <small>
                      {item.created_at} · {item.actor_id || "system"} ·{" "}
                      {item.result}
                    </small>
                  </div>
                  <code>
                    {item.resource_type}:{item.resource_id || "—"} · request{" "}
                    {item.request_id || "unknown"}
                  </code>
                </article>
              ))}
              {!audit.length && <p className="side-empty">暂无审计记录。</p>}
            </div>
          </section>
        </>
      )}

      {!isAdmin && (
        <div className="admin-notice">
          <strong>员工视图</strong>
          <span>
            你可以查看自己的账期、额度和有权限的用量。模型、规则、公司汇总与审计仅管理员可见。
          </span>
        </div>
      )}
    </div>
  );
}
