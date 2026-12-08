// 어두운 바탕 위의 점과 줄. 구체 화면의 되돌아보기(sphere/engine.ts)와 관계 지도(map/scene.ts)가 같은 모습으로 그린다.
// 모습은 시안(spike/sphere)의 drawGraph다. 한자는 원 안의 글자, 단어는 둥근 알약, 카테고리는 색을 넣은 알약이다.
// 자리와 크기는 그래프 좌표이고, 그릴 때 화면의 배율(s)을 곱한다. 줄의 굵기는 배율과 상관없이 같다.

export type GraphColors = {
  ink: string;
  sub: string;
  prov: string;
  blue: string;
  line: string;
  panel: string;
  glow: string;
  font: string;
};

export const DARK: GraphColors = {
  ink: "#eef1f8", sub: "#9aa3b8", prov: "#7d8bab", blue: "#7aa2ff", line: "rgba(255,255,255,.14)",
  panel: "rgba(16,20,34,.94)", glow: "rgba(122,162,255,.16)", font: "sans-serif",
};

// 점 하나의 모습. 색을 주지 않은 것은 기본(패널 바탕, 옅은 테두리, 밝은 글자)이다.
export type NodeLook = {
  shape: "circle" | "pill";
  label: string;
  // 원의 반지름, 또는 알약의 높이의 반
  radius: number;
  size: number;
  // 알약의 폭(배율 1). 한 번 재어 두면 그릴 때마다 재지 않는다
  width?: number;
  bold?: boolean;
  alpha?: number;
  fill?: string;
  stroke?: string;
  strokeWidth?: number;
  text?: string;
  dashed?: boolean;
  // 둘레에 옅게 번지는 빛(가운데)
  halo?: string;
  // 알약에서 이름 뒤에 작게 붙는 것(카테고리의 단어 수)
  note?: string;
  // 점 아래의 작은 글(가운데의 뜻)
  caption?: string;
  // 왼쪽 위 구석의 파란 동그라미(지나온 길의 번호)
  badge?: string;
};

const PILL_PAD = 14;
const NOTE_GAP = 6;

const fontOf = (look: Pick<NodeLook, "bold" | "size">, s: number, colors: GraphColors) =>
  `${look.bold ? 700 : 400} ${look.size * s}px ${colors.font}`;

// 점이 차지하는 상자(배율 1). 알약의 폭은 글자를 재서 정한다
export function lookBox(ctx: CanvasRenderingContext2D, look: NodeLook, colors: GraphColors) {
  if (look.shape === "circle") return { w: look.radius * 2, h: look.radius * 2 };
  return { w: pillWidth(ctx, look, colors), h: look.radius * 2 };
}

function pillWidth(ctx: CanvasRenderingContext2D, look: NodeLook, colors: GraphColors) {
  ctx.font = fontOf(look, 1, colors);
  let width = ctx.measureText(look.label).width;
  if (look.note) {
    ctx.font = `400 ${look.size * 0.85}px ${colors.font}`;
    width += NOTE_GAP + ctx.measureText(look.note).width;
  }
  return Math.max(width + PILL_PAD, look.radius * 2);
}

// 줄 여럿. 같은 모습끼리 한 번에 긋는다
export type LineStyle = { color: string; width?: number; dash?: readonly number[] };

export function drawLines(ctx: CanvasRenderingContext2D, style: LineStyle, lines: readonly (readonly [number, number, number, number])[]) {
  if (!lines.length) return;
  ctx.strokeStyle = style.color;
  ctx.lineWidth = style.width ?? 1;
  ctx.setLineDash(style.dash ?? []);
  ctx.beginPath();
  for (const [x1, y1, x2, y2] of lines) {
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
  }
  ctx.stroke();
  ctx.setLineDash([]);
}

// 지나온 길. 움직이는 파란 점선이다. now(밀리초)에 따라 흐른다
export function drawTrail(ctx: CanvasRenderingContext2D, colors: GraphColors, now: number, paths: readonly (readonly (readonly [number, number])[])[]) {
  ctx.strokeStyle = colors.blue;
  ctx.lineWidth = 2.5;
  ctx.setLineDash([6, 6]);
  ctx.lineDashOffset = -now / 40;
  ctx.beginPath();
  for (const path of paths) {
    path.forEach(([x, y], index) => {
      if (index) ctx.lineTo(x, y);
      else ctx.moveTo(x, y);
    });
  }
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.lineDashOffset = 0;
}

// 점 하나. (x, y)는 화면의 자리, s는 배율, alpha는 그래프 전체의 투명도다
export function drawNode(ctx: CanvasRenderingContext2D, colors: GraphColors, look: NodeLook, x: number, y: number, s: number, alpha: number) {
  const a = alpha * (look.alpha ?? 1);
  const r = look.radius * s;
  const w = look.shape === "circle" ? r * 2 : (look.width ?? pillWidth(ctx, look, colors)) * s;
  const outline = () => {
    ctx.beginPath();
    if (look.shape === "circle") ctx.arc(x, y, r, 0, Math.PI * 2);
    else if (ctx.roundRect) ctx.roundRect(x - w / 2, y - r, w, r * 2, r);
    else ctx.rect(x - w / 2, y - r, w, r * 2);
  };
  if (look.halo) {
    ctx.globalAlpha = a;
    ctx.fillStyle = look.halo;
    ctx.beginPath();
    const spread = 7 * s;
    if (look.shape === "circle") ctx.arc(x, y, r + spread, 0, Math.PI * 2);
    else if (ctx.roundRect) ctx.roundRect(x - w / 2 - spread, y - r - spread, w + spread * 2, (r + spread) * 2, r + spread);
    else ctx.rect(x - w / 2 - spread, y - r - spread, w + spread * 2, (r + spread) * 2);
    ctx.fill();
  }
  ctx.globalAlpha = a;
  ctx.fillStyle = look.fill ?? colors.panel;
  ctx.strokeStyle = look.stroke ?? colors.line;
  ctx.lineWidth = look.strokeWidth ?? 1;
  if (look.dashed) ctx.setLineDash([4, 3]);
  outline();
  ctx.fill();
  ctx.stroke();
  if (look.dashed) ctx.setLineDash([]);
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = look.text ?? colors.ink;
  ctx.font = fontOf(look, s, colors);
  if (look.note) {
    // 이름과 단어 수를 나란히. 둘을 합친 폭의 가운데에 둔다
    const name = ctx.measureText(look.label).width;
    ctx.font = `400 ${look.size * 0.85 * s}px ${colors.font}`;
    const note = ctx.measureText(look.note).width;
    const left = x - (name + NOTE_GAP * s + note) / 2;
    ctx.textAlign = "left";
    ctx.font = fontOf(look, s, colors);
    ctx.fillText(look.label, left, y + 0.5);
    ctx.font = `400 ${look.size * 0.85 * s}px ${colors.font}`;
    ctx.fillStyle = colors.sub;
    ctx.fillText(look.note, left + name + NOTE_GAP * s, y + 0.5);
    ctx.textAlign = "center";
  } else {
    ctx.fillText(look.label, x, y + (look.shape === "circle" ? 1 : 0.5));
  }
  if (look.caption) {
    ctx.fillStyle = colors.sub;
    ctx.font = `400 ${12 * s}px ${colors.font}`;
    ctx.fillText(look.caption, x, y + r + 13 * s);
  }
  if (look.badge) {
    ctx.font = `700 ${10 * s}px ${colors.font}`;
    const bw = Math.max(16 * s, ctx.measureText(look.badge).width + 8 * s);
    const bx = look.shape === "circle" ? x - r * 0.7 : x - w / 2 + 4 * s;
    const by = look.shape === "circle" ? y - r * 0.7 : y - r;
    ctx.fillStyle = colors.blue;
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(bx - bw / 2, by - 8 * s, bw, 16 * s, 8 * s);
    else ctx.rect(bx - bw / 2, by - 8 * s, bw, 16 * s);
    ctx.fill();
    ctx.fillStyle = "#0b1020";
    ctx.fillText(look.badge, bx, by + 0.5);
  }
}

// 구체의 되돌아보기와 관계 지도가 함께 쓰는 점의 모습
// main: 지나온 길의 자리(파란 테두리, 굵은 글자). current: 지금 자리(파랗게 칠한다). center: 관계 지도의 가운데(크고 빛난다)
export function kanjiLook(colors: GraphColors, label: string, { main = false, current = false, center = false } = {}): NodeLook {
  if (center) {
    return { shape: "circle", label, radius: 32, size: 34, bold: true, stroke: colors.blue, strokeWidth: 2.5, text: colors.blue, halo: colors.glow };
  }
  return {
    shape: "circle", label, radius: main ? 24 : 17, size: main ? 24 : 18, bold: main, alpha: main ? 1 : 0.75,
    fill: current ? colors.blue : colors.panel,
    stroke: main ? colors.blue : colors.line, strokeWidth: main ? 2 : 1,
    text: current ? colors.panel : main ? colors.blue : colors.ink,
  };
}

export function pillLook(colors: GraphColors, label: string, { main = false, current = false, center = false, quiet = false } = {}): NodeLook {
  if (center) {
    return { shape: "pill", label, radius: 20, size: 22, bold: true, stroke: colors.blue, strokeWidth: 2.5, text: colors.blue, halo: colors.glow };
  }
  return {
    shape: "pill", label, radius: 12, size: 13, bold: main, alpha: main ? 1 : 0.85,
    fill: current ? colors.blue : colors.panel,
    stroke: main ? colors.blue : colors.line, strokeWidth: main ? 2 : 1,
    text: current ? colors.panel : quiet ? colors.sub : colors.ink,
  };
}
