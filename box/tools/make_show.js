// Records the scenes in buddy/show.js as lists of shapes for the desk box: node box/tools/make_show.js
// Run it again after changing show.js. A test checks that you did. The format is described in box/README.md.
const fs = require("fs"), path = require("path"), crypto = require("crypto");
const root = path.join(__dirname, "../.."), source = path.join(root, "buddy/show.js"), out = path.join(root, "buddy/show");
let seed = 7;
Math.random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;  // the same recording every time
const Show = require(source);
const FPS = 20, GROUND = 126, WHEEL_FRAMES = 68;  // the wheel repeats after about 3.385 seconds
const STROKE = 1, RING = 2, OVAL = 3, FILL = 4, TEXT = 5;
const COLOURS = { mood: 0, toy: 1, spark0: 2, spark1: 3, spark2: 4, spark3: 5, ink: 6 };

const i16 = x => { const b = Buffer.alloc(2); b.writeInt16LE(Math.max(-32768, Math.min(32767, Math.round(x * 10)))); return b; };
const points = list => Buffer.concat(list.flatMap(([x, y]) => [i16(x), i16(y)]));

function trace(d) {  // an SVG path as straight pieces
  const words = d.match(/[a-zA-Z]|-?\d*\.?\d+/g), lines = [];
  let k = 0, op, x = 0, y = 0, line;
  const num = () => parseFloat(words[k++]);
  while (k < words.length) {
    if (/[a-zA-Z]/.test(words[k])) op = words[k++];
    const up = op.toUpperCase(), bx = op === up ? 0 : x, by = op === up ? 0 : y;
    if (up === "Z") { line.push([...line[0]]); [x, y] = line[0]; continue; }
    if (up === "M") { x = bx + num(); y = by + num(); lines.push(line = [[x, y]]); op = op === "M" ? "L" : "l"; continue; }
    if (up === "Q") {
      const [cx, cy, ex, ey] = [bx + num(), by + num(), bx + num(), by + num()], [sx, sy] = [x, y];
      for (let j = 1; j <= 8; j++) { const u = j / 8, v = 1 - u; line.push([v * v * sx + 2 * v * u * cx + u * u * ex, v * v * sy + 2 * v * u * cy + u * u * ey]); }
      x = ex; y = ey; continue;
    }
    if (up === "H") x = bx + num(); else if (up === "V") y = by + num(); else if (up === "L") { x = bx + num(); y = by + num(); } else throw new Error("path " + op);
    line.push([x, y]);
  }
  return lines;
}

function record(svg) {
  const ops = [], tags = /<(path|circle|ellipse|text)\b([^>]*?)\/?>(?:([^<]*)<\/text>)?/g;
  if (svg.replace(tags, "").trim()) throw new Error("unknown shape: " + svg.replace(tags, ""));
  for (const [, tag, rest, content] of svg.matchAll(tags)) {
    const a = Object.fromEntries([...rest.matchAll(/([\w-]+)="([^"]*)"/g)].map(m => [m[1], m[2]])), cls = a.class.split(" ");
    const spark = cls.find(c => c.startsWith("spark"));
    const colour = COLOURS[spark || (cls.includes("red") ? "spark0" : cls.includes("say") ? "ink" : cls.some(c => c.startsWith("toy") || c === "glow") ? "toy" : "mood")];
    const width = cls.includes("thin") ? 14 : 26, stroked = cls.includes("stick");
    if (tag === "path" && stroked) for (const l of trace(a.d)) ops.push(Buffer.from([STROKE, colour, width, l.length]), points(l));
    else if (tag === "path") for (const l of trace(a.d)) ops.push(Buffer.from([FILL, colour, cls.includes("solid") ? 255 : 41, l.length]), points(l));  // a glow is .16 see-through
    else if (tag === "text") { const t = Buffer.from(content); ops.push(Buffer.from([TEXT, colour, Math.round(a["font-size"] * 10), t.length]), points([[+a.x, +a.y]]), t); }
    else { const rx = +(a.rx ?? a.r), ry = +(a.ry ?? a.r); ops.push(Buffer.from([stroked ? RING : OVAL, colour, stroked ? width : 255, 0]), points([[+a.cx, +a.cy], [rx, ry]])); }
  }
  return Buffer.concat(ops);
}

fs.rmSync(out, { recursive: true, force: true }); fs.mkdirSync(out);
let total = 0;
for (const name of [...Show.names, ...Show.actions]) {
  const frames = [], loops = name === "wheel";
  let s = Show.start(name);
  while (name === "dance" && s.figs.length < 3) s = Show.start(name);
  for (let svg; frames.length < (loops ? WHEEL_FRAMES : 1000) && (svg = Show.tick(s, 1 / FPS, GROUND)) !== null;) {
    const middle = s.figs.reduce((sum, f) => sum + f.x, 0) / s.figs.length, look = Math.max(-16, Math.min(16, (middle - 125) / 6));
    const ops = record(svg), head = Buffer.alloc(3);
    head.writeUInt16LE(ops.length + 1, 0); head.writeInt8(Math.round(look), 2);  // boB watches
    frames.push(Buffer.concat([head, ops]));
  }
  // Scenes with nothing hanging from the ceiling can stand lower when there's no caption.
  const file = Buffer.concat([Buffer.from([1, FPS, (loops ? 1 : 0) | (s.scene.action || s.scene.stays ? 0 : 2), 0]), ...frames]);
  fs.writeFileSync(path.join(out, name + ".bin"), file); total += file.length;
  console.log(name.padEnd(13), frames.length, "frames", file.length, "bytes");
}
fs.writeFileSync(path.join(out, "index.json"), JSON.stringify({ made_from: crypto.createHash("sha256").update(fs.readFileSync(source)).digest("hex"), idle: Show.names, actions: Show.actions }, null, 1) + "\n");
console.log("total", total);
