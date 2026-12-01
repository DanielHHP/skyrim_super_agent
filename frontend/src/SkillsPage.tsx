import { useEffect, useState, type FormEvent } from "react";

import {
  ApiError,
  createSkill,
  deleteSkill,
  getSkill,
  listSkills,
  updateSkill,
  type SkillDetail,
  type SkillInput,
  type SkillSummary,
} from "./api";

const EMPTY_FORM: SkillInput = {
  name: "",
  description: "",
  content: "",
};

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    return `${error.message}（${error.code}）`;
  }
  return error instanceof Error ? error.message : "请求失败";
}

function formatTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "—";
  }
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export default function SkillsPage() {
  const [skills, setSkills] = useState<SkillSummary[]>([]);
  const [selected, setSelected] = useState<SkillDetail | null>(null);
  const [form, setForm] = useState<SkillInput>(EMPTY_FORM);
  const [editing, setEditing] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadList = async () => {
    const next = await listSkills();
    setSkills(next);
    return next;
  };

  useEffect(() => {
    let active = true;
    setLoading(true);
    loadList()
      .catch((reason) => {
        if (active) {
          setError(`Skill 列表加载失败：${errorText(reason)}`);
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  const openSkill = async (skill: SkillSummary) => {
    setLoadingDetail(true);
    setError(null);
    setNotice(null);
    try {
      const detail = await getSkill(skill.skill_id);
      setSelected(detail);
      setForm({
        name: detail.name,
        description: detail.description,
        content: detail.content,
      });
      setEditing(false);
    } catch (reason) {
      setError(`Skill 读取失败：${errorText(reason)}`);
    } finally {
      setLoadingDetail(false);
    }
  };

  const beginCreate = () => {
    setSelected(null);
    setForm(EMPTY_FORM);
    setEditing(true);
    setError(null);
    setNotice(null);
  };

  const beginEdit = () => {
    if (!selected) {
      return;
    }
    setForm({
      name: selected.name,
      description: selected.description,
      content: selected.content,
    });
    setEditing(true);
    setError(null);
    setNotice(null);
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (saving) {
      return;
    }
    if (!form.name.trim() || !form.content.trim()) {
      setError("名称和内容不能为空。");
      return;
    }
    if (new TextEncoder().encode(form.content).length > 200 * 1024) {
      setError("Skill 内容不能超过 200 KiB。");
      return;
    }
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const saved = selected
        ? await updateSkill(selected.skill_id, form)
        : await createSkill(form);
      setSelected(saved);
      setForm({
        name: saved.name,
        description: saved.description,
        content: saved.content,
      });
      setEditing(false);
      await loadList();
      setNotice("Skill 已保存到 MySQL；本课不会自动加载或执行其中内容。");
    } catch (reason) {
      setError(`Skill 保存失败：${errorText(reason)}`);
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    if (!selected || saving) {
      return;
    }
    if (
      !window.confirm(
        `确认删除 Skill「${selected.name}」？删除后列表和详情将不再显示。`,
      )
    ) {
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await deleteSkill(selected.skill_id);
      setSelected(null);
      setForm(EMPTY_FORM);
      setEditing(false);
      await loadList();
      setNotice("Skill 已软删除。");
    } catch (reason) {
      setError(`Skill 删除失败：${errorText(reason)}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="page-shell">
      <header className="page-heading">
        <div>
          <span className="eyebrow">WORK METHODS</span>
          <h1>Skill 管理</h1>
          <p>管理可复用的工作说明文本；运行时加载将在后续课程实现。</p>
        </div>
        <button
          className="button button--primary"
          type="button"
          onClick={beginCreate}
        >
          ＋ 新建 Skill
        </button>
      </header>

      {error && (
        <div className="chat-notice chat-notice--error" role="alert">
          <span>{error}</span>
          <button type="button" onClick={() => setError(null)}>
            关闭
          </button>
        </div>
      )}
      {notice && (
        <div className="chat-notice" role="status">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice(null)}>
            关闭
          </button>
        </div>
      )}

      <div className="skill-layout">
        <section className="page-card">
          <div className="task-panel-heading">
            <div>
              <h2>我的 Skill</h2>
              <p>仅展示当前服务端教学身份未删除的记录。</p>
            </div>
            <span className="count-pill">{skills.length}</span>
          </div>
          <div className="skill-list">
            {loading && <p className="message-loading">正在读取 Skill…</p>}
            {!loading && !skills.length && (
              <div className="empty-state">
                <h2>暂无 Skill</h2>
                <p>新建一份工作说明后，它会保存为可查看、可修改的文本资料。</p>
              </div>
            )}
            {skills.map((skill) => (
              <button
                className={
                  selected?.skill_id === skill.skill_id
                    ? "skill-list__item is-active"
                    : "skill-list__item"
                }
                key={skill.skill_id}
                type="button"
                onClick={() => void openSkill(skill)}
              >
                <strong>{skill.name}</strong>
                <span>{skill.description || "无描述"}</span>
                <span>更新于 {formatTime(skill.updated_at)}</span>
              </button>
            ))}
          </div>
        </section>

        <section className="page-card skill-editor">
          {!selected && !editing && (
            <div className="empty-state">
              <h2>选择或新建 Skill</h2>
              <p>内容按纯文本安全显示和编辑，不会在页面执行。</p>
            </div>
          )}
          {loadingDetail && (
            <p className="message-loading">正在读取详情…</p>
          )}
          {(selected || editing) && (
            <>
              <div className="task-panel-heading">
                <div>
                  <h2>{editing ? (selected ? "编辑 Skill" : "新建 Skill") : selected?.name}</h2>
                  <p>
                    {selected
                      ? `最近更新 ${formatTime(selected.updated_at)}`
                      : "内容保存成功不代表 Agent 已经使用。"}
                  </p>
                </div>
              </div>

              {editing ? (
                <form className="skill-form" onSubmit={(event) => void save(event)}>
                  <label>
                    名称
                    <input
                      maxLength={200}
                      value={form.name}
                      onChange={(event) =>
                        setForm((current) => ({
                          ...current,
                          name: event.target.value,
                        }))
                      }
                    />
                  </label>
                  <label>
                    描述
                    <input
                      maxLength={1000}
                      value={form.description}
                      onChange={(event) =>
                        setForm((current) => ({
                          ...current,
                          description: event.target.value,
                        }))
                      }
                    />
                  </label>
                  <label>
                    Markdown 工作说明
                    <textarea
                      aria-label="Markdown 工作说明"
                      value={form.content}
                      onChange={(event) =>
                        setForm((current) => ({
                          ...current,
                          content: event.target.value,
                        }))
                      }
                    />
                    <span className="skill-form__hint">
                      UTF-8 上限 200 KiB · 当前{" "}
                      {new TextEncoder().encode(form.content).length} B
                    </span>
                  </label>
                  <div className="skill-actions">
                    <button
                      className="button button--primary"
                      type="submit"
                      disabled={saving}
                    >
                      {saving ? "正在保存…" : "保存"}
                    </button>
                    <button
                      className="button"
                      type="button"
                      disabled={saving}
                      onClick={() => {
                        setEditing(false);
                        if (!selected) {
                          setForm(EMPTY_FORM);
                        } else {
                          setForm({
                            name: selected.name,
                            description: selected.description,
                            content: selected.content,
                          });
                        }
                      }}
                    >
                      取消
                    </button>
                  </div>
                </form>
              ) : (
                selected && (
                  <>
                    <div>
                      <strong>{selected.description || "无描述"}</strong>
                    </div>
                    <pre className="skill-content-view">{selected.content}</pre>
                    <div className="skill-actions">
                      <button
                        className="button button--primary"
                        type="button"
                        onClick={beginEdit}
                      >
                        编辑
                      </button>
                      <button
                        className="button button--danger"
                        type="button"
                        disabled={saving}
                        onClick={() => void remove()}
                      >
                        删除
                      </button>
                    </div>
                  </>
                )
              )}
            </>
          )}
        </section>
      </div>
    </div>
  );
}
