// boB's idle show: stick figures doing small scenes. To add one, add an entry to SCENES.
// Scenes with "action" act out what boB is doing, when the server asks for them by name; the rest play when it is idle.
//
// A pose is [lean, armA upper, armA lower, armB upper, armB lower, legA upper, legA lower, legB upper, legB lower, air, spin].
// Limb angles are in radians from hanging straight down, positive = forward. air = height off the ground.
const Show = (() => {
  const S = Math.sin, C = Math.cos, PI = Math.PI, abs = Math.abs;
  const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
  const ease = x => { x = clamp(x); return x * x * (3 - 2 * x); };
  const mix = (a, b, u) => a + (b - a) * u;
  const n = x => x.toFixed(1);
  const dot = (x, y, r, cls = "solid") => `<circle class="${cls}" cx="${n(x)}" cy="${n(y)}" r="${r}"/>`;
  const line = (d, cls = "stick") => `<path class="${cls}" d="${d}"/>`;
  const word = (x, y, t, size = 9) => `<text class="say" x="${n(x)}" y="${n(y)}" font-size="${size}">${t}</text>`;

  // --- poses ---
  const stand = t => [.03 * S(t * 2), -.15, .1, .15, .35, -.12, -.12, .12, .12, 0, 0];
  const walk = t => { const s = S(t * 9), c = C(t * 9); return [.08, -.6 * s, -.6 * s + .4, .6 * s, .6 * s + .4, .55 * s, .55 * s - .6 * clamp(c), -.55 * s, -.55 * s - .6 * clamp(-c), 0, 0]; };
  const run = t => { const s = S(t * 13), c = C(t * 13); return [.3, -s, -s + 1.5, s, s + 1.5, .9 * s, .9 * s - 1.3 * clamp(c), -.9 * s, -.9 * s - 1.3 * clamp(-c), 3 * abs(c), 0]; };
  const crouch = (k, arms = .4) => [.5 * k, arms, arms + .3, arms + .2, arms + .5, 1.1 * k, -.8 * k, 1.1 * k + .1, -.8 * k + .1, 0, 0];
  const lying = t => [0, 2.7, 3.6, .1, .2, -.05, -.05, .5, -.4, 0, -PI / 2];
  const dances = [
    t => [.15 * S(t * 6), 2.6 + .4 * S(t * 6), 2.9 + .5 * S(t * 6), -2.6 + .4 * S(t * 6), -2.9 + .5 * S(t * 6), .3 + .2 * S(t * 6), -.2, -.3 + .2 * S(t * 6), -.2, 2 * abs(S(t * 6)), 0],
    t => { const k = S(t * 6) > 0; return [k ? .15 : -.15, k ? 2.4 : -.6, k ? 2.4 : .5, -.8, .6, .35, .1, -.35, -.35, 0, 0]; },  // disco point
    t => [.1, 1.2 + .5 * S(t * 12), 1.9, -1.2 + .5 * S(t * 12), -1.9, .5 * S(t * 6), .5 * S(t * 6) - .5, -.5 * S(t * 6), -.5 * S(t * 6) - .5, 3 * abs(C(t * 6)), 0],
  ];

  // --- things the action scenes use ---
  const reach = (t, hit) => { const k = ease(t / hit) * (1 - ease((t - hit - .5) / .5)), p = stand(t); p[0] = .1 * k; p[1] = p[3] = mix(.1, 1.75 - .5 * ease((t - hit) / .15), k); p[2] = p[4] = p[1] + .15; return p; };
  const bulb = on => ({ action: true, marks: [140], secs: 3, act: (i, t) => reach(t, .5),
    props: (t, f, g) => { const lit = t > .55 ? on : !on, x = 200, y = 44, up = lit ? -3 : 3;
      return line(`M153 ${g - 38}h8v14h-8Z`, "stick thin") + line(`M157 ${g - 31}v${up}`, "stick toyline") + line(`M${x} -5V${y - 9}`, "stick thin")
        + (lit ? `<path class="glow" d="M${x - 6} ${y}L${x - 42} ${g}H${x + 42}L${x + 6} ${y}Z"/>` + [0, 1, 2, 3, 4].map(k => { const a = PI * k / 4; return line(`M${n(x + 11 * C(a))} ${n(y + 11 * S(a))}L${n(x + 15 * C(a))} ${n(y + 15 * S(a))}`, "stick thin toyline"); }).join("") : "")
        + `<circle class="${lit ? "toy" : "stick thin"}" cx="${x}" cy="${y}" r="7"/>`; } });
  const board = (x, g, inside) => line(`M${x} ${g - 48}h30v34h-30ZM${x + 5} ${g - 14}L${x} ${g}M${x + 25} ${g - 14}L${x + 30} ${g}`, "stick thin") + inside;
  const SHOTS = [...Array(14).keys()].map(k => ({ by: k % 2, at: .6 + k * .5, low: k % 4 > 1, fly: .75 })).concat([0, 1].map(by => ({ by, at: 7.9, fly: .6, last: true })));
  const HIT = 8.5;

  // The go-kart: parked at first, then across the screen five times. Says where the driver sits and which way they face.
  const PASSES = [[1.75, .75, 118, 300], [3, .6, 325, -75], [3.9, .55, -75, 325], [4.7, .5, 325, -75], [5.5, .9, -75, 325]];
  const kart = t => { let at = [118, 1]; for (const [from, secs, a, b] of PASSES) if (t >= from) { const u = clamp((t - from) / secs); at = [mix(a, b, a === 118 ? u * u : u), b > a ? 1 : -1, u < 1]; } return at; };

  // --- scenes: marks = where each figure stands; act returns a pose and may move the figure; props draws extras ---
  const SCENES = {
    wave: { marks: [125], secs: 4, act: (i, t) => { const p = stand(t); p[3] = 2.5; p[4] = 2.8 + .5 * S(t * 10); return p; },
      props: (t, [f]) => t > .6 && t < 3.4 ? word(f.head[0] + 12, f.head[1] - 6, "hi!") : "" },
    dance: { marks: [75, 125, 175], secs: 8, act: (i, t) => dances[(i + Math.floor(t / 2.7)) % 3](t),
      props: (t) => [0, 1, 2].map(k => { const u = (t * .4 + k / 3) % 1; return word(50 + k * 75 + 6 * S(t * 3 + k), mix(105, 70, u), "♪", 10); }).join("") },
    juggle: { marks: [125], secs: 7, act: (i, t) => [0, .5 + .25 * S(t * 11), 1.5 + .3 * S(t * 11), -.5 + .25 * S(t * 11), -1.5 + .3 * S(t * 11), -.15, -.1, .15, .1, 0, 0],
      props: (t, [f]) => [0, 1, 2].map(k => { const p = t * 1.3 + k * 2 / 3, u = p % 1, a = f.hands[Math.floor(p) % 2], b = f.hands[1 - Math.floor(p) % 2];
        return dot(mix(a[0], b[0], u), mix(a[1], b[1], u) - 4 * 32 * u * (1 - u) - 2, 2.6, "toy"); }).join("") },
    cartwheel: { marks: [35], secs: 4.2, act: (i, t, f) => { f.dir = 1; const u = clamp((t - .3) / 3.6); f.x = mix(35, 215, u);
      return u <= 0 || u >= 1 ? stand(t) : [0, 2.6, 2.6, -2.6, -2.6, .55, .55, -.55, -.55, 0, u * 6 * PI]; } },
    jacks: { marks: [95, 155], secs: 6, act: (i, t) => { const k = abs(S(t * 5 + i * .3)); return [0, .3 + 2.4 * k, .3 + 2.5 * k, -.3 - 2.4 * k, -.3 - 2.5 * k, .1 + .4 * k, .1 + .4 * k, -.1 - .4 * k, -.1 - .4 * k, 6 * abs(S(t * 10 + i * .6)), 0]; } },
    catch: { marks: [70, 180], secs: 8.8, act: (i, t, f) => { f.dir = i ? -1 : 1; const p = t / 1.1, mine = Math.floor(p) % 2 === i, u = p % 1, up = mine ? 1 - clamp(u * 4) : clamp(u * 4 - 3);
      const s = stand(t); s[1] = mix(1, 1.7, up); s[2] = mix(1.4, 2.1, up); s[3] = s[1] + .15; s[4] = s[2] + .1; s[9] = 3 * up; return s; },
      props: (t, f) => { const p = t / 1.1, k = Math.floor(p) % 2, u = p % 1, a = f[k].hands[0], b = f[1 - k].hands[0]; return dot(mix(a[0], b[0], u), mix(a[1], b[1], u) - 4 * 26 * u * (1 - u), 4, "toy"); } },
    duel: { marks: [104, 146], secs: 7, act: (i, t, f) => { f.dir = i ? -1 : 1; f.x = f.mark + 9 * S(t * 1.7); const k = S(t * 9 + i * 1.2);
      return [.12, 1.3 + .4 * k, 1.5 + .4 * k, -.9, -1.6, .55 + .1 * k, .1, -.5, -.6, 0, 0]; },
      props: (t, f) => { const tip = f.map((g, i) => { const h = g.hands[0], a = .45 + .6 * S(t * 9 + i * 1.2); return [h, [h[0] + g.dir * 17 * C(a), h[1] - 17 * S(a)]]; });
        const hit = S(t * 9) > .75 ? word(f[0].x + 17, f[0].head[1] - 4, "✶", 11) : ""; return tip.map(([a, b]) => line(`M${n(a[0])} ${n(a[1])}L${n(b[0])} ${n(b[1])}`, "stick thin toyline")).join("") + hit; } },
    trampoline: { marks: [125], secs: 9.6, act: (i, t) => { const u = (t / 1.2) % 1, flip = Math.floor(t / 1.2) % 3 === 2, a = 4 * 40 * u * (1 - u);
      return flip ? [.3, .9, 1.4, 1, 1.5, 1.6, -.6, 1.6, -.6, a + 9, u * 2 * PI] : [0, 1.2 + 1.2 * u, 1.6 + u, -1.2 - 1.2 * u, -1.6 - u, .25, -.05, -.25, -.4, a + 9, 0]; },
      props: (t, [f], g) => { const u = (t / 1.2) % 1, sag = u < .12 || u > .88 ? 4 : 0; return line(`M100 ${g - 9}Q125 ${g - 9 + sag * 2} 150 ${g - 9}M103 ${g - 9}V${g}M147 ${g - 9}V${g}`, "stick toyline"); } },
    weights: { marks: [125], secs: 8, act: (i, t) => { const u = (t % 4) / 4, k = ease(u * 4 - .6) * (1 - ease(u * 4 - 3)), shake = k > .95 ? .06 * S(t * 40) : 0;
      const low = crouch(1, .2), up = [0, 2.7 + shake, 3 + shake, -2.7 + shake, -3 + shake, .2, .1, -.2, -.1, 0, 0]; return low.map((x, j) => mix(x, up[j], k)); },
      props: (t, [f]) => { const x = f.x + 2, y = (f.hands[0][1] + f.hands[1][1]) / 2; return line(`M${n(x - 19)} ${n(y)}H${n(x + 19)}`, "stick thin") + [-19, -15, 15, 19].map(d => line(`M${n(x + d)} ${n(y - 6)}V${n(y + 6)}`, "stick toyline")).join(""); } },
    nap: { marks: [125], secs: 9, act: (i, t) => { const k = ease(t / 1.4) * (1 - ease((t - 7.8) / 1.1)), a = stand(t), b = lying(t); return a.map((x, j) => mix(x, b[j], k)); },
      props: (t, [f]) => t > 1.8 && t < 7.8 ? [0, 1, 2].map(k => { const u = ((t - 1.8) * .45 + k / 3) % 1; return t - 1.8 > k * .7 ? word(f.head[0] + 5 + 12 * u, f.head[1] - 8 - 24 * u, "z", 7 + 5 * u) : ""; }).join("") : "" },
    banana: { marks: [85], secs: 6.6, act: (i, t, f) => { f.dir = 1; f.x = mix(85, 130, clamp(t / 1.2)); if (t < 1.2) return walk(t); const k = ease((t - 1.2) / .45) * (1 - ease((t - 4) / .8));
      const a = stand(t), b = [0, 2.2, 2.6, 2.9, 3, .7, .5, .2, .05, 0, PI / 2]; if (t > 5) { a[1] = 1.9; a[2] = 2.5 + .4 * S(t * 16); } const p = a.map((x, j) => mix(x, b[j], k)); p[9] = t < 1.65 ? 16 * S(PI * clamp((t - 1.2) / .45)) : 0; return p; },
      props: (t, [f], g) => { const u = clamp((t - 1.2) / .9), x = 133 + 70 * u, y = g - 2 - 4 * 34 * u * (1 - u), stars = t > 1.8 && t < 4 ? [0, 1, 2].map(k => word(f.head[0] - 3 + 10 * C(t * 5 + k * 2.1), f.head[1] - 9 + 3 * S(t * 5 + k * 2.1), "✶", 7)).join("") : "";
        return (u < 1 ? line(`M${n(x - 5)} ${n(y + 1)}Q${n(x)} ${n(y - 7)} ${n(x + 5)} ${n(y + 1)}M${n(x)} ${n(y - 3)}V${n(y - 7)}`, "stick toyline") : "") + stars; } },
    skate: { marks: [28], secs: 4.6, act: (i, t, f) => { f.dir = 1; f.x = mix(28, 222, clamp(t / 4.6)); const u = clamp((t - 1.9) / .9), a = 4 * 22 * u * (1 - u), p = crouch(.45 + .3 * (u > 0 && u < 1)); p[1] = 1.5; p[2] = 1.7 + .2 * S(t * 5); p[3] = -1.5; p[4] = -1.7 + .2 * S(t * 5); p[5] += .25; p[7] -= .8; p[8] -= .3; p[9] = a + 5; return p; },
      props: (t, [f], g) => { const u = clamp((t - 1.9) / .9), y = g - 4 - 4 * 22 * u * (1 - u), x = f.x; return line(`M${n(x - 14)} ${n(y - 2)}L${n(x - 10)} ${n(y)}H${n(x + 10)}L${n(x + 14)} ${n(y - 2)}`, "stick toyline") + dot(x - 7, y + 2.5, 1.8, "toy") + dot(x + 7, y + 2.5, 1.8, "toy"); } },
    conga: { marks: [86, 64, 42], secs: 8, act: (i, t, f) => { f.dir = 1; f.x = f.mark + 14 * t; const s = S(t * 7), kick = Math.floor(t * 7 / PI) % 4 === 3 ? 1 : 0; return [.05, i ? 1.4 : 2.6 + .3 * s, i ? 1.5 : 2.9, i ? 1.5 : -2.6 + .3 * s, i ? 1.6 : -2.9, .4 * s + kick * .7, .3 * s - .3 + kick, -.4 * s, -.4 * s - .3, 2 * abs(s), 0]; } },
    highfive: { marks: [70, 180], secs: 6, act: (i, t, f) => { const u = t % 3, close = ease(u / .9) * (1 - ease((u - 1.8) / .9)); f.dir = i ? -1 : 1; f.x = mix(f.mark, i ? 136 : 114, close);
      if (u < .9) return run(t); if (u > 1.8) { f.dir *= -1; return u < 2.7 ? walk(t) : stand(t); } const j = clamp((u - .9) / .7), p = stand(t); p[1] = 2.1; p[2] = 2.3; p[9] = 4 * 16 * j * (1 - j); return p; },
      props: (t, f) => { const u = t % 3; return u > 1.1 && u < 1.6 ? word(125, f[0].hands[0][1] - 1, "✶", 9 + 14 * (u - 1.1)) + word(125, f[0].hands[0][1] - 14, "clap!", 8) : ""; } },
    romancandles: { marks: [45, 205], secs: 11.3,
      act: (i, t, f) => { f.dir = i ? -1 : 1;
        const aim = [.05, 1.6, 1.75, 1.5, 1.7, .35, .15, -.35, -.45, 0, 0], coming = SHOTS.find(s => s.by !== i && !s.last && abs(t - s.at - s.fly) < .28);
        if (t < HIT) { if (!coming) return aim; const k = C((t - coming.at - coming.fly) / .28 * PI / 2);
          if (coming.low) { aim[5] = .9 * k; aim[6] = -.9 * k; aim[7] = -.3; aim[8] = -1.3 * k; aim[9] = 17 * k; return aim; }
          const d = crouch(1.15 * k, 1.5); d[0] = .75 * k; return d; }
        const k = ease((t - HIT) / .4) * (1 - ease((t - 10.4) / .7)), a = stand(t), b = [0, 2.2, 2.6, 2.9, 3, .7, .5, .2, .05, 0, PI / 2], p = a.map((x, j) => mix(x, b[j], k));
        f.x = f.mark - f.dir * 12 * ease((t - HIT) / .4); p[9] = t < HIT + .4 ? 20 * S(PI * (t - HIT) / .4) : 0; return p; },
      props: (t, f, g) => { let out = "";
        if (t < HIT) f.forEach((m, i) => { const [x, y] = m.hands[0], flare = SHOTS.some(s => s.by === i && t > s.at && t < s.at + .15);
          out += line(`M${n(x - 3 * m.dir)} ${n(y + 1)}L${n(x + 13 * m.dir)} ${n(y - 4)}`, "stick toyline") + (flare ? word(x + 18 * m.dir, y - 1, "✶", 13) : ""); });
        SHOTS.forEach((s, k) => { const u = (t - s.at) / s.fly; if (u < 0 || u > (s.last ? 1 : 1.35)) return; const m = f[s.by], x0 = m.mark + 28 * m.dir, x1 = f[1 - s.by].mark, y1 = g - (s.last ? 24 : s.low ? 7 : 43);
          for (let j = 0; j < 5; j++) { const v = u - j * .045; if (v >= 0) out += dot(mix(x0, x1, v), mix(g - 33, y1, v) - 4 * (s.last ? 7 : 5) * v * (1 - v) + j * S(k + j * 2), 3.2 - j * .6, "spark" + k % 4); } });
        if (t > HIT) f.forEach((m, i) => { const u = t - HIT; if (u < .6) for (let j = 0; j < 9; j++) { const a = j * .7 + i, r = 34 * ease(u / .6); out += dot(m.mark + r * C(a), g - 24 + r * S(a), 2.4 * (1 - u / .6) + .3, "spark" + j % 4); }
          else if (t < 10.4) out += word(m.head[0] + 2 * S(t * 4), m.head[1] - 9 - 5 * ((t * 1.2) % 1), "~", 11) + word(m.head[0] + 5, m.head[1] - 14 - 6 * ((t * 1.2 + .5) % 1), "~", 9); });
        return out; } },
    // What boB is doing:
    lighton: bulb(true),
    lightoff: bulb(false),
    lever: { action: true, marks: [136], secs: 3.4, act: (i, t) => { const k = ease((t - .4) / .6), p = stand(t); p[0] = .1 + .25 * k; p[1] = p[3] = mix(1.9, 1.25, k); p[2] = p[4] = p[1] + .1; return p; },
      props: (t, [f], g) => { const k = ease((t - .4) / .6), [x, y] = f.hands[0], turn = Math.max(0, t - 1) * 3; const cog = (cx, cy, r, a) => `<circle class="stick thin toyline" cx="${cx}" cy="${cy}" r="${r}"/>` + [...Array(8).keys()].map(j => { const q = a + j * PI / 4; return line(`M${n(cx + r * C(q))} ${n(cy + r * S(q))}L${n(cx + (r + 3) * C(q))} ${n(cy + (r + 3) * S(q))}`, "stick thin toyline"); }).join("");
        return line(`M160 ${g}V${g - 12}h34v12`, "stick thin") + line(`M168 ${g - 12}L${n(x)} ${n(y)}`, "stick toyline") + dot(x, y, 2.6, "toy") + cog(186, g - 24, 8, turn) + cog(204, g - 34, 6, -turn * 8 / 6 + .3) + (k >= 1 && t < 1.7 ? word(180, g - 42, "✶", 10) : ""); } },
    search: { action: true, marks: [100], secs: 3.6, act: (i, t, f) => { f.x = f.mark + 45 * S(t * 1.75); f.dir = C(t * 1.75) >= 0 ? 1 : -1; const p = walk(t * .8); p[0] = .35; p[1] = 1.2; p[2] = 1.6; return p; },
      props: (t, [f]) => { const [x, y] = f.hands[0], d = f.dir; return line(`M${n(x)} ${n(y)}l${4 * d} -3`, "stick toyline") + `<circle class="stick thin toyline" cx="${n(x + 9 * d)}" cy="${n(y - 6)}" r="6"/>`; } },
    clock: { action: true, marks: [128], secs: 3.4, act: (i, t) => { const p = stand(t); p[1] = 1.6 + .35 * S(t * 9); p[2] = 1.7 + .35 * C(t * 9); return p; },
      props: (t, f, g) => { const x = 166, y = g - 27, a = t * 5, b = t * 5 / 6; return `<circle class="stick" cx="${x}" cy="${y}" r="17"/>` + line(`M${x - 11} ${y + 14}L${x - 16} ${g}M${x + 11} ${y + 14}L${x + 16} ${g}`) + line(`M${x} ${y}L${n(x + 12 * S(a))} ${n(y - 12 * C(a))}M${x} ${y}L${n(x + 8 * S(b))} ${n(y - 8 * C(b))}`, "stick thin toyline"); } },
    alarm: { action: true, marks: [95], secs: 6, act: (i, t) => { const p = dances[0](t * 1.5); p[9] = 9 * abs(S(t * 8)); return p; },
      props: (t, f, g) => { const x = 160 + 2 * S(t * 60), y = g - 24 - 3 * abs(S(t * 9)); return `<circle class="stick toyline" cx="${n(x)}" cy="${n(y)}" r="15"/>` + line(`M${n(x)} ${n(y - 9)}V${n(y)}H${n(x + 7)}`, "stick thin") + line(`M${n(x - 15)} ${n(y - 12)}q2 -9 11 -9M${n(x + 15)} ${n(y - 12)}q-2 -9 -11 -9M${n(x - 9)} ${n(y + 13)}l-4 6M${n(x + 9)} ${n(y + 13)}l4 6`, "stick toyline")
        + (S(t * 12) > 0 ? word(x + 30, y - 12, "ring!", 10) : word(x - 28, y - 18, "ring!", 10)); } },
    write: { action: true, marks: [132], secs: 3.6, act: (i, t) => { const p = stand(t); p[1] = 1.95 - .35 * clamp(t / 2.6) + .08 * S(t * 22); p[2] = p[1] + .3; return p; },
      props: (t, f, g) => board(150, g, [0, 1, 2].map(k => { const u = clamp((t - .3 - k * .8) / .7); return u ? line(`M155 ${g - 40 + k * 9}h${n(20 * u)}`, "stick thin toyline") : ""; }).join("")) },
    crossoff: { action: true, marks: [132], secs: 2.8, act: (i, t) => { const p = stand(t); p[1] = 1.8 + .1 * S(t * 10); p[2] = p[1] + .2; if (t > 1.5) { p[1] = 2.7; p[2] = 2.9; p[3] = -2.7; p[4] = -2.9; p[9] = 7 * abs(S((t - 1.5) * 7)); } return p; },
      props: (t, f, g) => board(150, g, [0, 1, 2].map(k => line(`M155 ${g - 40 + k * 9}h20`, "stick thin")).join("") + line(`M153 ${g - 31}h${n(24 * clamp((t - .4) / .6))}`, "stick toyline") + (t > 1 ? word(188, g - 27, "✓", 13) : "")) },
    file: { action: true, marks: [128], secs: 3.4, act: (i, t) => reach(t, 1.1),
      props: (t, [f], g) => { const u = ease((t - 1.1) / .4), open = 10 * ease(t / .5) * (1 - ease((t - 1.7) / .3)), x = mix(f.hands[0][0], 156, u), y = mix(f.hands[0][1], g - 27, u);
        return line(`M158 ${g}v-44h24v44M158 ${g - 15}h24M158 ${g - 30}h24M168 ${g - 7}h4M168 ${g - 37}h4`, "stick thin") + line(`M158 ${g - 30}h${n(-open)}v13h${n(open)}`, "stick thin") + (t < 1.5 ? line(`M${n(x - 3)} ${n(y - 9)}h8v10h-8Z`, "stick thin toyline") : t > 2 ? word(170, g - 50, "saved", 9) : ""); } },
    toss: { action: true, marks: [105], secs: 3, act: (i, t) => { const k = ease((t - .5) / .25), p = stand(t); p[1] = mix(-1.2, 1.9, k); p[2] = mix(-1.6, 2.2, k); if (t > 1.6) { p[1] = 2.7; p[3] = -2.7; p[2] = 2.9; p[4] = -2.9; } return p; },
      props: (t, [f], g) => { const u = clamp((t - .7) / .8), h = f.hands[0]; return line(`M165 ${g - 18}l3 18h14l3 -18Z`, "stick thin") + (u < 1 ? dot(mix(u ? 118 : h[0], 175, u), mix(u ? g - 38 : h[1], g - 14, u) - 4 * 26 * u * (1 - u), 3.2, "toy") : ""); } },
    wheel: { action: true, instant: true, marks: [125], secs: 600, act: (i, t) => { const p = run(t); p[9] = 10; return p; },
      props: (t, f, g) => { const r = 31, y = g - 6 - r, a = t * 3.4; return `<circle class="stick thin toyline" cx="125" cy="${y}" r="${r}"/>` + [...Array(12).keys()].map(k => { const q = a + k * PI / 6; return line(`M${n(125 + (r - 4) * C(q))} ${n(y + (r - 4) * S(q))}L${n(125 + r * C(q))} ${n(y + r * S(q))}`, "stick thin toyline"); }).join("") + line(`M108 ${g}L125 ${y}L142 ${g}`, "stick thin"); } },
    balloon: { marks: [125], secs: 6.4, stays: true, act: (i, t, f) => { const up = 5.2 * clamp(t - 1.2, 0, 9) ** 2; f.x = f.mark + 7 * S(up / 20); const p = stand(t); p[1] = 2.8; p[2] = 3; if (up > 0) { p[5] = .2 * S(t * 6); p[7] = -.2 * S(t * 6); p[6] = p[5] - .2; p[8] = p[7] - .2; } p[9] = up; return p; },
      props: (t, [f]) => { const [x, y] = f.hands[0]; return line(`M${n(x)} ${n(y)}Q${n(x + 3)} ${n(y - 9)} ${n(x)} ${n(y - 18)}`, "stick thin") + `<ellipse class="toy" cx="${n(x)}" cy="${n(y - 27)}" rx="8" ry="9.5"/>`; } },
    gokart: { marks: [88], secs: 6.5, act: (i, t, f) => { const [x, dir] = kart(t), k = clamp((t - .4) / .5), sit = ease(k), last = t > 5.4; f.dir = dir; f.x = mix(88, x, sit);
      const a = stand(t), b = [-.12, 1, 1.5, .9, 1.4, 1.5, 1.2, 1.4, 1.1, 0, 0]; if (last) { b[3] = 2.6 + .3 * S(t * 20); b[4] = 2.8 + .5 * S(t * 20); }
      const p = a.map((v, j) => mix(v, b[j], sit)); p[9] = 6 * sit + 4 * 16 * k * (1 - k) + (t > 1 ? .5 * S(t * 45) : 0); return p; },
      props: (t, f, g) => { const [x, d, going] = kart(t), y = g + (t > 1 ? .5 * S(t * 45) : 0), X = v => n(x + d * v), Y = v => n(y - v);
        const wheel = (at, r) => `<circle class="stick" cx="${X(at)}" cy="${n(g - r)}" r="${r - 1.3}"/>` + [0, 1].map(j => { const a = x / r + j * PI / 2, c = (r - 2) * C(a), e = (r - 2) * S(a); return line(`M${n(x + d * at - c)} ${n(g - r - e)}L${n(x + d * at + c)} ${n(g - r + e)}`, "stick thin"); }).join("");
        const body = `<path class="solid red" d="M${X(-15)} ${Y(5)}L${X(-15)} ${Y(10)}L${X(14)} ${Y(10)}L${X(30)} ${Y(5)}Z"/>` + line(`M${X(-15)} ${Y(5)}L${X(-15)} ${Y(10)}L${X(14)} ${Y(10)}L${X(30)} ${Y(5)}ZM${X(-7)} ${Y(10)}L${X(-11)} ${Y(23)}M${X(-15)} ${Y(10)}L${X(-19)} ${Y(16)}M${X(-23)} ${Y(16)}H${X(-15)}`, "stick red")
          + line(`M${X(17)} ${Y(10)}L${X(12)} ${Y(19)}M${X(9.5)} ${Y(17)}L${X(14)} ${Y(22)}`, "stick thin") + wheel(-12, 6) + wheel(20, 5);
        const wind = going ? [27, 19, 9].map((h, j) => line(`M${X(-30 - 5 * j)} ${Y(h)}H${X(-58 - 9 * ((j * 2 + t * 9) % 3))}`, "stick thin")).join("") : "";
        const smoke = t > 1 && t < 2.5 ? [0, 1, 2, 3].map(j => { const u = (t * 1.6 + j / 4) % 1; return dot(97 - 24 * u, g - 8 - 12 * u, 1 + 2.6 * S(PI * u)); }).join("") : "";
        return body + wind + smoke + (t > 1.05 && t < 2.3 ? word(118 + S(t * 50), g - 56, "vroom!", 12) : "") + (t > 5.6 && t < 6.4 ? word(125, g - 60, "woohoo!", 12) : ""); } },
  };

  // --- drawing ---
  function draw(f, ground) {
    const p = f.pose, turn = p[10], go = (from, a, len) => [from[0] + S(a - turn * -1) * len, from[1] + C(a - turn * -1) * len];
    const hip = [0, 0], up = PI - p[0], neck = go(hip, up, 14), head = go(neck, up, 5.5), shoulder = go(hip, up, 12);
    const limb = (from, a, b, l) => { const mid = go(from, a, l); return [from, mid, go(mid, b, l)]; };
    const parts = [[hip, neck], limb(shoulder, p[1], p[2], 7.5), limb(shoulder, p[3], p[4], 7.5), limb(hip, p[5], p[6], 9), limb(hip, p[7], p[8], 9)];
    const low = Math.max(head[1] + 5, ...parts.flat().map(q => q[1]));
    const put = q => [f.x + f.dir * q[0], ground - 1.3 - p[9] - low + q[1]];
    f.hands = [put(parts[1][2]), put(parts[2][2])];
    f.head = put(head);
    return line(parts.map(part => "M" + part.map(q => put(q).map(n).join(" ")).join("L")).join("")) + dot(...f.head, 4.6);
  }

  function start(name) {
    const scene = SCENES[name], all = scene.marks.length, count = name === "dance" ? 1 + Math.floor(Math.random() * all) : all;
    const figs = scene.marks.slice(0, count).map((mark, i) => {
      if (name === "dance") mark = 125 + (i - (count - 1) / 2) * 50;
      if (scene.instant) return { mark, x: mark, dir: 1, pose: run(0) };
      if (scene.action) return { mark, x: -12, dir: 1, pose: run(0) };  // straight in, facing the props
      const left = mark < 125 || (mark === 125 && Math.random() < .5);
      return { mark, x: left ? -15 - (name === "conga" ? 22 * i : 0) : 265, dir: left ? 1 : -1, pose: walk(0) };
    });
    return { name, scene, figs, t: 0, clock: 0, phase: "enter" };
  }

  /** Move the scene on by dt seconds. Returns SVG, or null when it's over. */
  function tick(s, dt, ground) {
    s.t += dt; s.clock += dt;
    if (s.phase === "enter" && s.figs.every(f => f.x === f.mark)) { s.phase = "act"; s.t = 0; }
    if (s.phase === "act" && s.t > s.scene.secs) {
      if (s.scene.stays) return null;
      s.phase = "leave"; s.t = 0;
      s.figs.forEach(f => { f.dir = f.x >= 125 ? 1 : -1; });
    }
    if (s.phase === "leave" && s.figs.every(f => f.x < -14 || f.x > 264)) return null;
    s.figs.forEach((f, i) => {
      let want;
      if (s.phase === "act") want = s.scene.act(i, s.t, f);
      else if (s.phase === "enter") {
        const gap = f.mark - f.x, step = (s.scene.action ? 170 : 48) * dt;
        f.x = abs(gap) <= step ? f.mark : f.x + Math.sign(gap) * step;
        want = f.x === f.mark ? stand(s.clock) : (s.scene.action ? run : walk)(s.clock);
      } else { f.x += f.dir * (s.scene.action ? 90 : 55) * dt; want = walk(s.clock + i); }
      const k = 1 - Math.exp(-dt * 16);  // limbs ease into place; height and spin are exact
      f.pose = f.pose.map((x, j) => j < 9 ? mix(x, want[j], k) : want[j]);
    });
    const people = s.figs.map(f => draw(f, ground)).join("");
    return people + (s.phase === "act" && s.scene.props ? s.scene.props(s.t, s.figs, ground) : "");
  }

  return { names: Object.keys(SCENES).filter(k => !SCENES[k].action), actions: Object.keys(SCENES).filter(k => SCENES[k].action), secs: name => SCENES[name].secs, start, tick };
})();
if (typeof module !== "undefined") module.exports = Show;
