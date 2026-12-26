// Joins the page and the scene: the scroll position goes in; words and the places of the buttons come out.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const ramp = (a, b, x) => { const t = clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); };

// when each text comes, stays and goes, in the scene's own measure
const WHEN = [[0.74, 0.96, 1.46, 1.62], [1.76, 1.96, 2.36, 2.5], [2.74, 2.96, 3.5, 3.64], [3.86, 4.04, 4.6, 4.74], [4.92, 5.1, 5.54, 5.68], [5.9, 6.08, 99, 100]];
const LENGTH = 6.45, SCREENS = 8.6, FIRST = 1.12;      // the story in that measure, and in screens of scrolling

export async function startStory({ clock, step, press, plug, lost }) {
  const root = document.documentElement, box = $(".story"), stage = $(".stage"), hero = $(".hero"), h1 = $("h1"), lede = $(".lede"), play = $(".play"), spots = $(".spots"), steps = $$(".step"), dial = $(".dial");
  const [{ createScene }] = await Promise.all([import("./scene/scene.js"), document.fonts.load("800 30px 'Libre Franklin'")]);
  const canvas = $("#scene"); let scene = null, gone = false;
  // a graphics chip under pressure may take the picture away: go on with the still page, at the same place in the text
  canvas.addEventListener("webglcontextlost", () => {
    if (gone) return; gone = true; scene?.allow(false); const here = steps.find((el) => el.classList.contains("here"));
    root.classList.remove("live", "ready"); delete root.dataset.layout; [hero, ...steps].forEach((el) => el.removeAttribute("style")); lost(); here?.scrollIntoView({ block: "center", behavior: "instant" });
  });
  scene = createScene({ canvas, clock }); scene.before = step;

  const make = (label, tip, fn) => { const b = Object.assign(document.createElement("button"), { type: "button" }), t = Object.assign(document.createElement("span"), { textContent: tip }); b.setAttribute("aria-label", label); b.append(t); b.addEventListener("click", fn); spots.append(b); return b; };
  const cards = clock.tasks.map((t) => make(`Run “${t.title}” now`, "Run now", () => press(t.id))), plugSpot = make("Pull the plug, or put it back", "The plug", plug);

  let screenH = 1, top = 0;
  function measure() {
    if (gone) return;
    const w = stage.clientWidth, h = stage.clientHeight, s = stage.getBoundingClientRect(), layout = root.layoutFor(w, h); screenH = h; top = box.offsetTop; root.dataset.layout = layout;
    const keep = hero.style.transform; hero.style.transform = "none"; const y = (el, side) => (el.getBoundingClientRect()[side] - s.top) / h, x = (el) => (el.getBoundingClientRect().right - s.left) / w;
    const room = layout === "tall" ? [0.015, y(lede, "bottom") + 0.012, 0.985, y(play, "top") - 0.005] : [Math.max(x(h1), layout === "low" ? 0.36 : 0.38) - 0.005, layout === "low" ? 0.05 : 0.045, 0.995, 0.985];
    hero.style.transform = keep; scene.resize(w, h, layout, room);
  }

  const show = (el, o, t) => { el.style.opacity = o.toFixed(3); el.style.transform = t; el.style.visibility = o < 0.005 ? "hidden" : "visible"; };
  const put = (el, r) => { el.style.transform = `translate(${r.x.toFixed(1)}px, ${r.y.toFixed(1)}px)`; el.style.width = `${r.w.toFixed(1)}px`; el.style.height = `${r.h.toFixed(1)}px`; };
  let at = 0;
  scene.onFrame = (u) => {
    if (gone) return; at = u; shade.style.opacity = Math.min(1, ramp(0.4, 0.8, u)).toFixed(3); shade.style.setProperty("--deep", (ramp(2.5, 2.8, u) * (1 - ramp(3.6, 3.85, u))).toFixed(3));
    show(hero, 1 - ramp(0.1, 0.45, u), `translateY(${(-u * 30).toFixed(2)}vh)`);
    steps.forEach((el, k) => { const [a, b, c, d] = WHEN[k], i = ramp(a, b, u), o = ramp(c, d, u), v = i * (1 - o); show(el, v, `translateY(${((1 - i) * 70 - o * 70).toFixed(1)}px)`); el.classList.toggle("here", v > 0.6); });
    const here = u < 0.12; spots.classList.toggle("here", here); if (here) { put(dial, scene.dialBox()); cards.forEach((b, k) => put(b, scene.cardBox(k))); put(plugSpot, scene.plugBox()); }
  };

  const shade = $(".shade");
  const toU = (y) => ((y - top) / screenH) * (LENGTH / SCREENS);
  measure(); scene.setScroll(toU(scrollY), true);
  new ResizeObserver(() => { measure(); scene.setScroll(toU(scrollY)); }).observe(stage);
  const point = (e, inside) => { const s = stage.getBoundingClientRect(); scene.pointer(e.clientX - s.left, e.clientY - s.top, inside && e.clientY < s.bottom); };
  addEventListener("pointermove", (e) => { if (e.pointerType !== "touch") point(e, true); }, { passive: true });
  root.addEventListener("pointerleave", () => scene.pointer(0, 0, false));

  let near = true; const run = () => scene.allow(near && !document.hidden && !gone);
  new IntersectionObserver(([e]) => { near = e.isIntersecting; run(); }).observe(stage); document.addEventListener("visibilitychange", run); run();
  requestAnimationFrame(() => { if (!gone) root.classList.add("ready"); });
  return { scene, scroll: (y) => scene.setScroll(toU(y)), get watched() { return near && !gone && (at < 0.2 || at > 5.95); }, get end() { return top + SCREENS * screenH; }, get first() { return top + (FIRST * SCREENS / LENGTH) * screenH; } };
}
