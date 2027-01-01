import { useEffect, useRef } from "react";

/** Brings an answer on screen when it arrives, so on a projector the audience sees it without a manual scroll.
 *  `block: "start"` puts its top under the sticky nav (give the element a scroll-mt class); "nearest" scrolls only if it is off screen. */
export function useScrollIntoView<T extends HTMLElement>(value: unknown, block: ScrollLogicalPosition = "start") {
  const ref = useRef<T>(null);
  useEffect(() => {
    if (!value) return;
    // Wait a moment for the answer's layout to settle: a smooth scroll started while content below is still
    // rendering stops short. (A block body also matters: newer browsers return a Promise, which React would take for a cleanup.)
    const t = setTimeout(() => { ref.current?.scrollIntoView({ behavior: "smooth", block }); }, 120);
    return () => clearTimeout(t);
  }, [value, block]);
  return ref;
}
