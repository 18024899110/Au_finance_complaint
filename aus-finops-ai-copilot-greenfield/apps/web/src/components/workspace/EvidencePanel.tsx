import { StatusBadge } from "@/components/workspace/StatusBadge";
import type { EvidenceProjection } from "@/types/api";

interface EvidencePanelProps {
  readonly evidence: readonly EvidenceProjection[];
}

// 1. 输入：调用方传入的 EvidencePanel 函数参数。
// 2. 逻辑：执行 EvidencePanel 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function EvidencePanel({ evidence }: EvidencePanelProps) {
  return (
    <section aria-labelledby="evidence-heading">
      <div className="panel-heading">
        <h2 id="evidence-heading">Evidence Ledger</h2>
        <span>{evidence.length} 项</span>
      </div>
      {evidence.length === 0 ? (
        <p className="empty-state">暂无有效 Evidence。</p>
      ) : (
        <ul className="record-list">
          {evidence.map((item) => (
            <li key={item.evidence_id} className="evidence-row">
              <div>
                <strong>{item.claim_type}</strong>
                <p>{item.statement}</p>
                <small>重要性: {item.materiality}</small>
              </div>
              <div className="record-status">
                <StatusBadge status={item.verification_status} />
                {item.extraction_quality ? <small>提取: {item.extraction_quality}</small> : null}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
