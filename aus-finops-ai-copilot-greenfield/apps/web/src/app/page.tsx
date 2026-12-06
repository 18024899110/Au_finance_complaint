import Link from "next/link";

export default function HomePage() {
  return (
    <main className="landing-shell">
      <p className="eyebrow">AUS FinOps AI Copilot</p>
      <h1>受控案件工作台</h1>
      <p>
        本前端只展示后端已授权的投影。身份、租户范围、审批、附件就绪、Draft 与导出门禁均由后端执行。
      </p>
      <Link className="primary-link" href="/cases">查看授权案件</Link>
    </main>
  );
}
