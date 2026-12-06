import { StatusBadge } from "@/components/workspace/StatusBadge";
import type { DraftView, EffectiveComplianceResult } from "@/types/api";

interface DraftPanelProps {
  readonly draft: DraftView | null;
  readonly compliance: EffectiveComplianceResult | null;
}

// 1. 输入：调用方传入的 DraftPanel 函数参数。
// 2. 逻辑：执行 DraftPanel 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function DraftPanel({ draft, compliance }: DraftPanelProps) {
  if (!draft) {
    return (
      <section aria-labelledby="draft-heading">
        <div className="panel-heading">
          <h2 id="draft-heading">Draft 与合规</h2>
        </div>
        <p className="empty-state">尚未生成 Draft。执行能力由后端运行时门禁决定。</p>
      </section>
    );
  }

  return (
    <section aria-labelledby="draft-heading">
      <div className="panel-heading">
        <h2 id="draft-heading">Draft v{draft.version.version_no}</h2>
        <StatusBadge status={compliance?.evaluation.status ?? "not_evaluated"} />
      </div>
      <div className="draft-content">
        {draft.sections.map((section) => (
          <article key={section.section_id}>
            <h3>{section.heading_key}</h3>
            <p>{section.text}</p>
          </article>
        ))}
      </div>
      {compliance ? (
        <p className="compliance-summary">
          阻断 Finding: {compliance.effective_blocking_finding_ids.length} · 警告: {compliance.warning_finding_ids.length}
        </p>
      ) : null}
      <p className="hint">文件导出暂未启用，当前仅显示在线回复。</p>
    </section>
  );
}
