// The workshop at night: a boarded wall, one warm lamp, a cable and its socket.
import { DirectionalLight, DoubleSide, Group, HemisphereLight, Mesh, MeshBasicMaterial, MeshStandardMaterial, PerspectiveCamera, PlaneGeometry, PMREMGenerator, Scene } from "../vendor/three.js";
import { Cable, add, brass, canvas2d, clamp, damp, enamel, lerp, matte, pin, ring, rod, slab, smooth, steel, texture, turned } from "./kit.js";
import { drawWall } from "./print.js";
import { CHIN, SOCKET, lamp as PLACE } from "./places.js";

/** A spot light, made from the parts of three.js that this page ships. */
class Spot extends DirectionalLight {
  constructor(color, intensity, angle, penumbra) {
    super(color, intensity); Object.assign(this, { type: "SpotLight", isDirectionalLight: false, isSpotLight: true, distance: 0, decay: 2, angle, penumbra, map: null });
    this.shadow.isDirectionalLightShadow = false; this.shadow.camera = new PerspectiveCamera((angle * 360) / Math.PI, 1, 2, 24); this.shadow.camera.updateProjectionMatrix();
  }
}

/** What the enamel and the brass reflect: the lamp, a cold window far away, a dark room. */
export function reflections(renderer) {
  const room = new Scene(), pm = new PMREMGenerator(renderer), panel = (w, h, col, k, x, y, z) => { const m = new Mesh(new PlaneGeometry(w, h), new MeshBasicMaterial({ color: col, side: DoubleSide })); m.material.color.multiplyScalar(k); m.position.set(x, y, z); m.lookAt(0, 0, 0); room.add(m); };
  const shell = new Mesh(slab(40, 40, 40, 0.5, 0.1).translate(0, 0, -20), new MeshBasicMaterial({ color: "#2a211b", side: DoubleSide })); room.add(shell);
  panel(6, 3.4, "#ffdcb4", 16, 2.5, 9, 8); panel(2.2, 9, "#b4bfcb", 2.4, -13, 3, 7); panel(9, 1.2, "#ffb878", 2.6, 4, -9, 9); panel(1.2, 7, "#ffd9b0", 3.5, 13, 2, 6); panel(5, 5, "#ffcf9c", 1.1, 8, 7, 14);
  const t = pm.fromScene(room, 0.02).texture; pm.dispose(); return t;
}

export function makeRoom(small, reflection) {
  const g = new Group(), wc = canvas2d(1536, 1536); drawWall(wc); const map = texture(wc, { repeat: 1 }); map.repeat.set(4.2, 3.2);
  const wall = new Mesh(new PlaneGeometry(56, 44), new MeshStandardMaterial({ map, roughness: 0.78, metalness: 0, envMap: reflection, envMapIntensity: 0.4 })); wall.position.set(2, -5, 0); wall.receiveShadow = true; g.add(wall);

  const light = new Spot("#ffe6c8", 430, 0.66, 0.85), [fx, fy, fz] = PLACE.from, [ax, ay, az] = PLACE.at; light.position.set(fx, fy, fz); light.target.position.set(ax, ay, az); light.castShadow = true;
  light.shadow.mapSize.setScalar(small ? 1024 : 2048); light.shadow.radius = 2.2; light.shadow.bias = -0.0006; light.shadow.normalBias = 0.03; g.add(light, light.target);
  const night = new HemisphereLight("#95a1ad", "#3a3c3f", 1.15); g.add(night);
  // the lamp itself: an enamelled shade on a swan neck, let down from above
  const shade = new Group(); shade.position.set(1.5, 5.95, 2.9); shade.rotation.x = 0.28; g.add(shade);
  add(shade, turned(smooth([[1.25, -0.42], [1.27, -0.36], [1.1, -0.1], [0.7, 0.18], [0.34, 0.32], [0.22, 0.5], [0.2, 0.78], [0, 0.8]], 7), 72), enamel("#1f2b26", { side: DoubleSide }), 0, 0, 0, false);
  const white = new MeshBasicMaterial({ color: "#ffe2bd", side: DoubleSide }); add(shade, turned(smooth([[1.22, -0.415], [1.06, -0.13], [0.66, 0.13], [0.3, 0.24], [0, 0.26]], 7), 64), white, 0, 0, 0, false);
  const bulb = add(shade, turned(smooth([[0, -0.36], [0.2, -0.28], [0.27, -0.08], [0.16, 0.12], [0.1, 0.24]], 6), 32), new MeshBasicMaterial({ color: "#fff6e6", side: DoubleSide }), 0, 0, 0, false);
  const hung = new Group(); g.add(hung); hung.add(shade); const neck = new Cable(hung, steel({ color: "#4b443d" }), 0.075, 40); neck.lay([[1.5, 6.7, 2.68], [1.5, 7.5, 2.3], [1.5, 7.8, 1.2], [1.5, 7.2, 0.3], [1.5, 6.6, 0.05]]); neck.mesh.castShadow = false;

  // socket and plug
  const [sx, sy] = SOCKET, dark = enamel("#19120f", { clearcoatRoughness: 0.3 }), socket = new Group(); socket.position.set(sx, sy, 0); g.add(socket);
  add(socket, ring(0.62, 0, 0.1, 0.03, 48), matte("#6b5a49")); add(socket, ring(0.5, 0, 0.26, 0.07, 48), dark, 0, 0, 0.08); for (const s of [-1, 1]) { add(socket, ring(0.05, 0, 0.02, 0.008, 14), brass(), 0, s * 0.36, 0.33, false); add(socket, ring(0.055, 0, 0.012, 0, 14), matte("#050403"), s * 0.13, 0, 0.332, false); }
  const plug = new Group(); g.add(plug); add(plug, ring(0.34, 0, 0.2, 0.05, 40), dark); add(plug, ring(0.24, 0, 0.3, 0.09, 40), dark, 0, 0, 0.16); for (const s of [-1, 1]) add(plug, pin(0.042, 0.3), brass(), s * 0.13, 0, -0.29);
  const grip = new Group(); plug.add(grip); add(grip, rod(0.1, 0.34, 20), dark, 0, -0.32, 0.26);
  const cable = new Cable(g, matte("#231915", { roughness: 0.7 }), 0.062, 60); let out = -1;
  /** 0: in the socket, 1: hanging down. */
  function pull(t) {
    if (t === out) return; out = t; const a = clamp(t * 2.4), b = clamp((t - 0.3) / 0.7), fall = b < 0.72 ? (b / 0.72) ** 2 : 1 - Math.sin(((b - 0.72) / 0.28) * Math.PI) * 0.07;
    plug.position.set(sx - 0.95 * fall, sy - 1.0 * fall, lerp(lerp(0.34, 0.95, a), 0.42, fall)); plug.rotation.set(1.05 * fall, -0.5 * fall, 0.75 * fall);
    plug.updateMatrixWorld(); const p = grip.localToWorld(plug.position.clone().set(0, -0.46, 0.26)), q = grip.localToWorld(plug.position.clone().set(0, -0.9, 0.26));
    const y0 = CHIN.top - CHIN.h + 0.32; cable.lay([[2.5, y0, 0.9], [2.86, y0 - 0.05, 0.75], [3.1, y0 - 0.5, 0.4], [lerp(3.6, 3.2, fall), sy - lerp(1.12, 1.62, fall), 0.24], [q.x, Math.max(q.y, sy - 1.75), Math.max(0.2, q.z)], [p.x, p.y, p.z]]);
  }
  pull(0);

  let level = 1;
  return {
    g, wall, light, night, shade, plug, socket, pull,
    /** The lamp follows the power; it takes a moment, like a real bulb. */
    glow(want, dt, now) {
      const was = level; level = dt === undefined ? want : damp(level, want, want > level ? 7 : 12, dt); const f = want > 0.9 && level < 0.93 && level > 0.2 ? 0.75 + 0.25 * Math.sin(now * 71) * Math.sin(now * 43) : 1, k = level * f;
      light.intensity = 430 * k; night.intensity = lerp(1.7, 1.15, level); white.color.set("#ffe2bd").multiplyScalar(0.05 + 0.95 * k); bulb.material.color.set("#fff6e6").multiplyScalar(0.06 + 0.94 * k);
      return Math.abs(level - want) > 0.003 || Math.abs(was - level) > 0.001;
    },
    /** Where the lamp points. It leans a little towards whatever the story is about. */
    aim(x, y, z) { light.target.position.set(x, y, z); light.target.updateMatrixWorld(); },
    /** Lets the lamp down into the picture, 0 to 1. The light itself stays where it is. */
    lower(t) { hung.position.y = (1 - t) * 7; hung.visible = t > 0; },
    get level() { return level; },
  };
}
