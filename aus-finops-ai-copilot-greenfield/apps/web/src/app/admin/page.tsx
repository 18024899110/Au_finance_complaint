import Link from "next/link";

export default function AdminPage() {
  return (
    <section aria-labelledby="admin-heading">
      <p className="eyebrow">Administration</p>
      <h1 id="admin-heading">系统管理</h1>
      <p className="page-subtitle">管理页面只展示受控元数据；Case、Evidence、Draft 和政策正文保持隔离。</p>
      <ul className="case-list">
        <li className="case-card"><div><h2>官方来源白名单</h2><p>来源、状态和配置版本元数据。</p></div><Link className="primary-link" href="/admin/official-sources">打开</Link></li>
      </ul>
    </section>
  );
}
