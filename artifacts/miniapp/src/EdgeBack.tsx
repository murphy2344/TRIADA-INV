import { flushSync } from "react-dom";
import { useLayoutEffect, useRef } from "react";
import { ChevronLeft } from "lucide-react";

// Only a detached, inert visual copy. No mounted components or extra data subscriptions.
export function capturePage() {
  const page = document.querySelector<HTMLElement>(".app-shell > main");
  if (!page || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const layer = document.createElement("div");
  layer.className = "swipe-preview";
  layer.inert = true;
  layer.setAttribute("aria-hidden", "true");
  const rect = page.getBoundingClientRect();
  const copy = page.cloneNode(true) as HTMLElement;
  copy.querySelectorAll("dialog, iframe, [hidden], script").forEach(node => node.remove());
  copy.querySelectorAll("[id]").forEach(node => node.removeAttribute("id"));
  copy.querySelectorAll("input,textarea").forEach(node => {
    if (node instanceof HTMLInputElement && node.type === "search") return;
    node.remove();
  });
  const canvas = page.querySelector<HTMLCanvasElement>("canvas.terminal-price-canvas");
  if (canvas?.width && canvas.height) copy.querySelector<HTMLCanvasElement>("canvas.terminal-price-canvas")?.getContext("2d")?.drawImage(canvas, 0, 0);
  Object.assign(copy.style, { position: "absolute", top: rect.top + "px", left: rect.left + "px", width: rect.width + "px" });
  layer.append(copy);
  return layer;
}

// Keep gesture updates outside React. The edge owns only the first 16 CSS pixels.
export function EdgeBack({ back, preview }: { back: () => void; preview?: HTMLElement }) {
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
    let reveal: Animation | undefined;
    let frame = 0;
    const paint = () => {
      frame = 0;
      page.style.translate = distance + "px";
      if (preview) preview.style.transform = "translateX(" + ((distance - width) * .18) + "px)";
    };
    const reset = () => {
      pointer = -1;
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
      reveal?.cancel();
      preview?.remove();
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
        if (commit) {
          flushSync(() => action.current());
          // The revealed destination is already visible at the end of the drag.
          if (preview && !reduced.matches) {
            const target = document.querySelector<HTMLElement>(".app-shell > main");
            target?.getAnimations({ subtree: true }).forEach(effect => {
              if (effect instanceof CSSAnimation && ["screen-enter", "open-detail"].includes(effect.animationName)) effect.finish();
            });
          }
        }
      };
      if (!distance || reduced.matches) return complete();
      if (frame) { cancelAnimationFrame(frame); paint(); }
      // Near the end of a long swipe leave only a short settling motion.
      const remaining = commit ? width - distance : distance;
      const duration = Math.round(115 + Math.min(1, remaining / width) * 125);
      const timing = { duration, easing: "cubic-bezier(.2,.8,.2,1)", fill: "forwards" as const };
      if (preview) reveal = preview.animate([
        { transform: preview.style.transform }, { transform: "translateX(" + (commit ? 0 : -width * .18) + "px)" },
      ], timing);
      animation = page.animate([
        { translate: distance + "px" }, { translate: (commit ? width : 0) + "px" },
      ], timing);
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
        if (preview && !reduced.matches) page.before(preview);
        page.classList.add("returning");
        handle.classList.add("dragging");
      }
      distance = Math.min(width, Math.max(0, dx));
      if (e.timeStamp > lastTime) speed = (e.clientX - lastX) / (e.timeStamp - lastTime);
      lastX = e.clientX;
      lastTime = e.timeStamp;
      if (!reduced.matches && !frame) frame = requestAnimationFrame(paint);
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
    window.addEventListener("orientationchange", reset);
    return () => {
      reset();
      handle.removeEventListener("pointerdown", down);
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", up);
      handle.removeEventListener("lostpointercapture", cancel);
      handle.removeEventListener("pointercancel", cancel);
      window.removeEventListener("pointerdown", interrupt, true);
      window.removeEventListener("blur", reset);
      window.removeEventListener("orientationchange", reset);
    };
  }, [preview]);
  return <div ref={edge} className="back-edge" aria-hidden="true"><ChevronLeft size={24}/></div>;
}
