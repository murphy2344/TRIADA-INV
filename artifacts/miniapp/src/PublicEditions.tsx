import { useEffect, useState } from "react";
import { getPublicEditions, type PublicEdition } from "./api";

export function PublicEditions({ initData, preview }: { initData: string; preview: boolean }) {
  const [editions, setEditions] = useState<PublicEdition[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (preview || !initData) return;
    const controller = new AbortController();
    setFailed(false);
    getPublicEditions(initData, controller.signal).then(result => setEditions(result.editions))
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [initData, preview, revision]);
  return <section className="panel public-editions">
    <div className="public-editions-heading"><div><span className="eyebrow">TRIADA INTELLIGENCE</span><h2>Обзоры рынка</h2></div>
      {!preview && <button type="button" className="public-editions-refresh" onClick={() => setRevision(v => v + 1)}>Обновить</button>}</div>
    <p className="data-footnote">Последние опубликованные обзоры TRIADA · не поток котировок</p>
    {preview ? <p className="empty-state">Доступно внутри Telegram</p> : failed ? <p className="empty-state">Не удалось загрузить. Повторите обновление.</p> : !editions ? <p className="empty-state">Загружаем обзоры…</p> : editions.map(edition =>
      <details className="public-edition" key={edition.kind}>
        <summary><span><b>{edition.title}</b><small>{edition.published_at ? new Date(edition.published_at).toLocaleString("ru-RU") : "Пока нет публикации"}</small></span><span aria-hidden="true" className="public-edition-chevron">›</span></summary>
        <div className="public-edition-body">{edition.body ?? "Обзор появится после следующей публикации в группе."}</div>
      </details>)}
  </section>;
}
