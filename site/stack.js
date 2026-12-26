// The stack of rule cards: one is pulled out, the ones below it slide down to make room.
export const SPRING = (() => {                             // a soft spring, sampled for CSS
  const pts = []; for (let i = 0; i <= 40; i++) { const t = i / 40; pts.push((1 - Math.exp(-7.2 * t) * Math.cos(6.2 * t)).toFixed(4)); }
  pts[40] = "1"; return `linear(${pts.join(",")})`;
})();

export function startStack(stack, calm) {
  const cards = [...stack.children], buttons = cards.map((c) => c.querySelector("button")), top = (el) => el.getBoundingClientRect().top;
  function open(i) {
    const was = cards.findIndex((c) => c.classList.contains("on")), to = was === i ? -1 : i, before = cards.map(top), h0 = stack.offsetHeight;
    cards.forEach((c) => c.getAnimations().forEach((a) => a instanceof CSSTransition || a.cancel()));
    cards.forEach((c, k) => { c.classList.toggle("on", k === to); buttons[k].setAttribute("aria-expanded", String(k === to)); });
    if (calm.matches) return;
    const kept = before[i] - top(cards[i]); if (Math.abs(kept) > 1 && was >= 0 && was < i) scrollBy({ top: -kept, behavior: "instant" });      // the card you pressed stays under your finger
    cards.forEach((c, k) => {
      c.style.zIndex = k; const d = before[k] - top(c); if (Math.abs(d) < 1) return;
      c.animate([{ transform: `translateY(${d}px)` }, { transform: "none" }], { duration: 720, easing: SPRING, delay: Math.min(5, Math.abs(k - i)) * 14, fill: "backwards" });
    });
    if (to >= 0) [...cards[to].querySelector(".about").children].forEach((el, n) => el.animate([{ opacity: 0, transform: "translateY(14px)" }, { opacity: 1, transform: "none" }], { duration: 380, delay: 90 + n * 60, easing: "cubic-bezier(.2,.8,.2,1)", fill: "backwards" }));
    if (stack.offsetHeight !== h0) stack.style.overflow = "visible";
  }
  buttons.forEach((b, i) => {
    b.addEventListener("click", () => open(i));
    b.addEventListener("keydown", (e) => { const d = { ArrowDown: 1, ArrowUp: -1 }[e.key]; if (d) { e.preventDefault(); buttons[(i + d + buttons.length) % buttons.length].focus(); } });
  });
}
