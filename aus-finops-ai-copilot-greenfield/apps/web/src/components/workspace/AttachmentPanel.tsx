import { StatusBadge } from "@/components/workspace/StatusBadge";
import type { ChangeEvent } from "react";
import type { AttachmentProjection } from "@/types/api";

interface AttachmentPanelProps {
  readonly attachments: readonly AttachmentProjection[];
  readonly canUpload: boolean;
  readonly canReprocess: boolean;
  readonly onUpload: (file: File) => Promise<void>;
  readonly onReprocess: (attachmentId: string) => Promise<void>;
  readonly mutationError: string | null;
}

// 1. 输入：调用方传入的 AttachmentPanel 函数参数。
// 2. 逻辑：执行 AttachmentPanel 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function AttachmentPanel({
  attachments,
  canUpload,
  canReprocess,
  onUpload,
  onReprocess,
  mutationError,
}: AttachmentPanelProps) {
  // 1. 输入：调用方传入的 upload 函数参数。
  // 2. 逻辑：执行 upload 所属的页面、组件或客户端交互逻辑。
  // 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
  // 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
  const upload = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file !== undefined) await onUpload(file);
  };

  return (
    <section aria-labelledby="attachments-heading">
      <div className="panel-heading">
        <h2 id="attachments-heading">附件状态</h2>
        <span>{attachments.length} 个</span>
      </div>
      {canUpload ? (
        <label className="file-control">
          上传附件
          <input type="file" onChange={upload} />
        </label>
      ) : null}
      {mutationError ? <p className="mutation-error" role="alert">安全代码: {mutationError}</p> : null}
      {attachments.length === 0 ? (
        <p className="empty-state">当前案件没有可展示的附件。</p>
      ) : (
        <ul className="record-list">
          {attachments.map((attachment) => (
            <li key={attachment.attachment_id} className="record-row">
              <div>
                <strong>附件 {shortId(attachment.attachment_id)}</strong>
                <p>
                  {attachment.authoritative_page_count ?? "-"} 页 · 版本 {attachment.version}
                </p>
              </div>
              <div className="record-status">
                <StatusBadge status={attachment.processing_status} />
                {attachment.extraction_quality ? (
                  <small>OCR: {attachment.extraction_quality}</small>
                ) : null}
                {attachment.warning_codes.length > 0 ? (
                  <small>警告: {attachment.warning_codes.join(", ")}</small>
                ) : null}
                {attachment.failure_code ? <small>原因: {attachment.failure_code}</small> : null}
                {canReprocess && attachment.processing_status === "failed" ? (
                  <button type="button" onClick={() => void onReprocess(attachment.attachment_id)}>
                    重新处理
                  </button>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// 1. 输入：调用方传入的 shortId 函数参数。
// 2. 逻辑：执行 shortId 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
function shortId(value: string): string {
  return value.slice(0, 8);
}
