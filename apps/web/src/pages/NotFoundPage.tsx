import { Link } from "react-router-dom";

export function NotFoundPage() {
  return (
    <main className="page">
      <section className="page__body">
        <h1 className="page__title">页面不存在</h1>
        <p className="page__muted">链接可能已失效，或地址输入有误。</p>
        <div className="page__actions">
          <Link className="button" to="/">
            回到首页
          </Link>
        </div>
      </section>
    </main>
  );
}
