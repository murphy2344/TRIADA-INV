import { useLayoutEffect, useRef } from "react";
import { ChevronLeft } from "lucide-react";

// Keep gesture updates outside React. The edge owns only the first 16 CSS pixels.
export function EdgeBack({ back }: { back: () => void }) {
  const edge = useRef<HTMLDivElement>(null);
  const action = useRef(back);
  useLayoutEffect(() => { action.current = back; });
  useLayoutEffect(() => {
    const handle = edge.current!;
    const dialog = handle.closest("dialog");
    const page = dialog ?? handle.parentElement!.querySelector("main")!;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    let pointer = -1, start = 0, top = 0, width = 0, distance = 0;
    let lastX = 0, lastTime = 0, speed = 0;
    let animation: Animation | undefined;
    const reset = () => {
      pointer = -1;
      animation?.cancel();
      animation = undefined;
      page.style.removeProperty("translate");
      page.classList.remove("returning");
      handle.classList.remove("dragging");
    };
    const finish = (commit: boolean) => {
      pointer = -1;
      const complete = () => {
        reset();
        if (commit) action.current();
      };
      if (!distance || reduced.matches) return complete();
      animation = page.animate([
        { translate: distance + "px" }, { translate: (commit ? width : 0) + "px" },
      ], { duration: commit ? 185 : 220, easing: "cubic-bezier(.2,.8,.2,1)", fill: "forwards" });
      animation.onfinish = complete;
    };
    const down = (e: PointerEvent) => {
      if (animation || e.pointerType === "mouse" || !e.isPrimary) return;
      pointer = e.pointerId;
      start = lastX = e.clientX;
      lastTime = e.timeStamp;
      top = e.clientY;
      width = window.innerWidth;
      distance = speed = 0;
      handle.setPointerCapture(pointer);
    };
    const move = (e: PointerEvent) => {
      if (pointer !== e.pointerId) return;
      const dx = e.clientX - start;
      const dy = Math.abs(e.clientY - top);
      if (!distance) {
        if (Math.max(Math.abs(dx), dy) < 7) return;
        if (dx <= dy * 1.3) return reset();
        page.classList.add("returning");
        handle.classList.add("dragging");
      }
      distance = Math.min(width, Math.max(0, dx));
      if (e.timeStamp > lastTime) speed = (e.clientX - lastX) / (e.timeStamp - lastTime);
      lastX = e.clientX;
      lastTime = e.timeStamp;
      if (!reduced.matches) page.style.translate = distance + "px";
    };
    const up = (e: PointerEvent) => {
      if (pointer !== e.pointerId) return;
      const velocity = e.timeStamp - lastTime < 90 ? speed : 0;
      finish(velocity > -.35 && (distance >= width * .36 || (distance >= 48 && velocity > .55)));
    };
    const cancel = (e: PointerEvent) => { if (pointer === e.pointerId) finish(false); };
    const interrupt = (e: PointerEvent) => { if (!e.isPrimary && pointer !== -1) reset(); };
    handle.addEventListener("pointerdown", down);
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", up);
    handle.addEventListener("lostpointercapture", cancel);
    handle.addEventListener("pointercancel", cancel);
    window.addEventListener("pointerdown", interrupt, true);
    window.addEventListener("blur", reset);
    return () => {
      reset();
      handle.removeEventListener("pointerdown", down);
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", up);
      handle.removeEventListener("lostpointercapture", cancel);
      handle.removeEventListener("pointercancel", cancel);
      window.removeEventListener("pointerdown", interrupt, true);
      window.removeEventListener("blur", reset);
    };
  }, []);
  return <div ref={edge} className="back-edge" aria-hidden="true"><ChevronLeft size={24}/></div>;
}
