// 힘으로 자리를 잡는다. 구체 화면의 되돌아보기(sphere/graph.ts)와 관계 지도(map/scene.ts)가 함께 쓴다.
// 점끼리 밀고, 줄은 당기고, 가운데로 조금 끈다. 열(heat)이 식으며 멈춘다. 시안(spike/sphere)의 stepGraph 그대로이고,
// 크기를 아는 점(w, h)은 겹치지 않게 떼어 놓는다. 한 걸음은 1/60초다. 부르는 쪽이 지난 시간만큼 몇 걸음씩 부른다.

export type Body = {
  x: number;
  y: number;
  vx: number;
  vy: number;
  // 점이 차지하는 상자(그래프 좌표). 있으면 겹치지 않게 떼어 놓는다
  w?: number;
  h?: number;
};

export type ForceOptions = {
  // 줄의 쉬는 길이
  rest: (a: number, b: number) => number;
  // 가운데로 끄는 힘. 화면이 가로로 길면 위아래로 더 세게 끌어 옆으로 늘어놓는다(stretch > 1)
  gravity?: number;
  stretch?: number;
  // 이 점은 가운데(0, 0)로 세게 끈다. 관계 지도의 가운데다
  anchor?: number;
  // 겹치지 않게 비워 둘 거리
  gap?: number;
};

export const HEAT_FLOOR = 0.04;
const REPEL = 2600;
const SPRING = 0.03;
const GRAVITY = 0.004;
const DAMPING = 0.8;
const COOLING = 0.993;
const ANCHOR = 0.05;
const MAX_STEP = 6;
// 겹친 것을 한 걸음에 떼어 놓는 거리. 큰 점이 새로 생겨도 이웃이 튀지 않고 밀려난다
const MAX_PUSH = 4;

export function stepForce(nodes: Body[], edges: readonly (readonly [number, number])[], heat: number, options: ForceOptions) {
  const { rest, gravity = GRAVITY, stretch = 1, anchor = -1, gap = 0 } = options;
  for (let i = 0; i < nodes.length; i++) {
    for (let j = i + 1; j < nodes.length; j++) {
      const a = nodes[i], b = nodes[j];
      const dx = a.x - b.x, dy = a.y - b.y;
      const d2 = dx * dx + dy * dy + 30;
      const f = REPEL / d2 * heat;
      const d = Math.sqrt(d2);
      a.vx += dx / d * f; a.vy += dy / d * f;
      b.vx -= dx / d * f; b.vy -= dy / d * f;
    }
  }
  for (const [i, j] of edges) {
    const a = nodes[i], b = nodes[j];
    const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1;
    const f = (d - rest(i, j)) * SPRING * heat;
    a.vx += dx / d * f; a.vy += dy / d * f;
    b.vx -= dx / d * f; b.vy -= dy / d * f;
  }
  // 가로가 넓으면(stretch > 1) 위아래로 세게, 세로가 길면 옆으로 세게 끈다
  const gx = gravity / stretch ** 1.5, gy = gravity * stretch ** 1.5;
  nodes.forEach((o, index) => {
    if (index === anchor) {
      // 가운데는 식어도 같은 빠르기로 제자리에 온다(누른 점이 가운데로 미끄러져 온다)
      o.vx -= o.x * ANCHOR;
      o.vy -= o.y * ANCHOR;
    } else {
      o.vx -= o.x * gx * heat;
      o.vy -= o.y * gy * heat;
    }
    o.vx *= DAMPING; o.vy *= DAMPING;
    // 처음에 한데 모여 있으면 서로 미는 힘이 커서 튀어 나간다. 한 걸음에 MAX_STEP까지만 간다
    const speed = Math.hypot(o.vx, o.vy);
    if (speed > MAX_STEP) { o.vx *= MAX_STEP / speed; o.vy *= MAX_STEP / speed; }
    o.x += o.vx; o.y += o.vy;
  });
  if (gap >= 0) separate(nodes, gap, anchor);
  return Math.max(HEAT_FLOOR, heat * COOLING);
}

// 겹친 상자를 덜 겹친 쪽(가로나 세로)으로 반씩 떼어 놓는다(한 걸음에 MAX_PUSH까지). 가운데는 움직이지 않는다
function separate(nodes: Body[], gap: number, anchor: number) {
  for (let i = 0; i < nodes.length; i++) {
    const a = nodes[i];
    if (a.w === undefined || a.h === undefined) continue;
    for (let j = i + 1; j < nodes.length; j++) {
      const b = nodes[j];
      if (b.w === undefined || b.h === undefined) continue;
      let dx = b.x - a.x, dy = b.y - a.y;
      const ox = (a.w + b.w) / 2 + gap - Math.abs(dx);
      const oy = (a.h + b.h) / 2 + gap - Math.abs(dy);
      if (ox <= 0 || oy <= 0) continue;
      // 같은 자리에 겹쳐 있으면 차례로 정한 쪽으로 뗀다(같은 입력이면 같은 그림)
      if (dx === 0 && dy === 0) {
        dx = (j - i) % 2 ? 1 : -1;
        dy = (i + j) % 3 - 1;
      }
      const share = i === anchor ? [0, 1] : j === anchor ? [1, 0] : [0.5, 0.5];
      // 떼어 놓은 쪽으로는 둘이 같은 빠르기가 된다(부딪혀 붙는다). 그러지 않으면 줄이 다시 당겨 떨며 돈다
      if (ox < oy) {
        const push = Math.sign(dx || 1) * Math.min(ox, MAX_PUSH);
        a.x -= push * share[0]; b.x += push * share[1];
        const v = (a.vx + b.vx) / 2;
        a.vx = v; b.vx = v;
      } else {
        const push = Math.sign(dy || 1) * Math.min(oy, MAX_PUSH);
        a.y -= push * share[0]; b.y += push * share[1];
        const v = (a.vy + b.vy) / 2;
        a.vy = v; b.vy = v;
      }
    }
  }
}

// 가장 빠른 점의 빠르기(한 걸음에 움직이는 거리). 이만큼 작고 식었으면 멈춘 것으로 본다
export function maxSpeed(nodes: readonly Body[]) {
  let speed = 0;
  for (const o of nodes) speed = Math.max(speed, Math.abs(o.vx) + Math.abs(o.vy));
  return speed;
}
