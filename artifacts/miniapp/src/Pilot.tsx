import { useEffect, useRef, useState } from "react";
import { sendPilotEvent } from "./api";

export function usePilot(initData: string, id?: number) {
  const key = id ? `triada:pilot:${id}` : "";
  const [member, setMember] = useState(false);
  const [status, setStatus] = useState("");
  const busy = useRef(false);

  useEffect(() => {
    setMember(!!key && localStorage.getItem(key) === "enrolled");
  }, [key]);

  useEffect(() => {
    if (!member || !initData || !key || localStorage.getItem(key) !== "enrolled") return;
    let pending = false;
    const record = () => {
      const day = new Date().toISOString().slice(0, 10);
      if (pending || document.hidden || localStorage.getItem(`${key}:visit`) === day ||
          localStorage.getItem(key) !== "enrolled") return;
      pending = true;
      void sendPilotEvent(initData, "visit").then(() => localStorage.setItem(`${key}:visit`, day))
        .catch(() => undefined).finally(() => { pending = false; });
    };
    record();
    document.addEventListener("visibilitychange", record);
    return () => document.removeEventListener("visibilitychange", record);
  }, [member, initData, key]);

  async function submit(event: "enrol" | "leave" | "value" | "pay", response = "") {
    if (busy.current || !initData || !key) return;
    busy.current = true;
    setStatus("");
    if (event === "leave") {
      localStorage.removeItem(key);
      localStorage.removeItem(`${key}:visit`);
      setMember(false);
    }
    try {
      await sendPilotEvent(initData, event, response);
      if (event === "enrol") {
        localStorage.setItem(key, "enrolled");
        setMember(true);
      }
      setStatus(event === "leave" ? "Участие завершено." : event === "enrol" ? "Вы в пилоте." : "Ответ принят.");
    } catch {
      setStatus(event === "leave" ? "Сбор посещений выключен на этом устройстве." : "Не удалось отправить. Попробуйте ещё раз.");
    } finally {
      busy.current = false;
    }
  }

  return { member, status, submit };
}

export function PilotPanel({ pilot }: { pilot: ReturnType<typeof usePilot> }) {
  return <section className="panel pilot-panel">
    <details className="original-edition"><summary>Пилот TRIADA</summary>
      {!pilot.member ? <>
        <p>Помогите оценить пользу ленты для инвесторов. При участии TRIADA записывает дни открытия и ваши ответы под кодом участника. Позиции, суммы и имя в эти записи не входят.</p>
        <button className="text-action" onClick={() => void pilot.submit("enrol")}>Присоединиться</button>
      </> : <>
        <fieldset><legend>Была ли полезна персональная лента?</legend>
          <div className="filter-row">
            <button onClick={() => void pilot.submit("value", "useful")}>Да</button>
            <button onClick={() => void pilot.submit("value", "limited")}>Иногда</button>
            <button onClick={() => void pilot.submit("value", "none")}>Нет</button>
          </div>
        </fieldset>
        <fieldset><legend>Готовы платить за этот сценарий?</legend>
          <div className="filter-row">
            <button onClick={() => void pilot.submit("pay", "yes")}>Да</button>
            <button onClick={() => void pilot.submit("pay", "depends")}>Зависит от цены</button>
            <button onClick={() => void pilot.submit("pay", "no")}>Нет</button>
          </div>
        </fieldset>
        <button className="text-action" onClick={() => void pilot.submit("leave")}>Выйти из пилота</button>
      </>}
      {pilot.status && <p role="status">{pilot.status}</p>}
    </details>
  </section>;
}
