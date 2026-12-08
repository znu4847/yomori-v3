// 구체 화면의 계산. 그리는 것과 손가락은 engine.ts에 있다. 여기의 것은 화면 없이 시험한다.

export type Quat = [number, number, number, number];
export type Vec3 = [number, number, number];

// 구 위의 자리(피보나치 격자). i번째 한자가 [x, y, z] 하나를 갖는다. 고르게 퍼지고 극에 몰리지 않는다.
export function spherePoints(count: number) {
  const points = new Float32Array(count * 3);
  const golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < count; i++) {
    const y = 1 - 2 * (i + 0.5) / count;
    const r = Math.sqrt(1 - y * y);
    const t = golden * i;
    points[i * 3] = Math.cos(t) * r;
    points[i * 3 + 1] = y;
    points[i * 3 + 2] = Math.sin(t) * r;
  }
  return points;
}

export const qmul = (a: Quat, b: Quat): Quat => [
  a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1],
  a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
  a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3],
  a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2],
];

export function qnorm(q: Quat): Quat {
  const l = Math.hypot(q[0], q[1], q[2], q[3]) || 1;
  return [q[0] / l, q[1] / l, q[2] / l, q[3] / l];
}

export function qaxis(x: number, y: number, z: number, angle: number): Quat {
  const s = Math.sin(angle / 2);
  return [x * s, y * s, z * s, Math.cos(angle / 2)];
}

// 회전 행렬(행 우선 3×3)
export function qmat([x, y, z, w]: Quat) {
  return [
    1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w),
    2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
    2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y),
  ];
}

export function rotate(m: number[], [x, y, z]: Vec3): Vec3 {
  return [m[0] * x + m[1] * y + m[2] * z, m[3] * x + m[4] * y + m[5] * z, m[6] * x + m[7] * y + m[8] * z];
}

export function slerp(a: Quat, b: Quat, t: number): Quat {
  let d = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3];
  let bb = b;
  if (d < 0) {
    d = -d;
    bb = [-b[0], -b[1], -b[2], -b[3]];
  }
  if (d > 0.9995) return qnorm([0, 1, 2, 3].map((i) => a[i] + (bb[i] - a[i]) * t) as Quat);
  const th = Math.acos(d), s = Math.sin(th), wa = Math.sin((1 - t) * th) / s, wb = Math.sin(t * th) / s;
  return [0, 1, 2, 3].map((i) => a[i] * wa + bb[i] * wb) as Quat;
}

// u를 v로 돌리는 사원수
export function fromTo(u: Vec3, v: Vec3): Quat {
  const d = u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
  if (d > 0.99999) return [0, 0, 0, 1];
  if (d < -0.99999) return qaxis(0, 1, 0, Math.PI);
  const ax: Vec3 = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
  const l = Math.hypot(...ax);
  return qaxis(ax[0] / l, ax[1] / l, ax[2] / l, Math.acos(Math.max(-1, Math.min(1, d))));
}

// 한자 하나를 정면(z=1)으로 데려오는 회전. 굴러가는 시간은 돌 각도에 따라 길어진다.
export function turnTo(q: Quat, point: Vec3) {
  const v = rotate(qmat(q), point);
  const to = qnorm(qmul(fromTo(v, [0, 0, 1]), q));
  const angle = Math.acos(Math.min(1, Math.abs(q[0] * to[0] + q[1] * to[1] + q[2] * to[2] + q[3] * to[3]))) * 2;
  return { to, duration: 650 + angle * 380 };
}

export const ease = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

export const smooth = (a: number, b: number, x: number) => {
  const t = Math.max(0, Math.min(1, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};

// 원근의 거리. 구의 반지름이 1일 때 눈이 z=4에 있다.
export const DISTANCE = 4;
// 원근 때문에 보이는 테두리는 z=1/4에 있다. 그보다 뒤의 한자는 테두리 안쪽으로 접혀 겹친다. 그래서 거기서부터 지운다.
export const RIM_FROM = 0.25;
export const RIM_TO = 0.92;
// 이만큼 흐려진 가장자리의 한자는 누르지 않는다.
export const TAP_FROM = 0.4;
// 이만큼 넘게 확대하면 판의 글자가 흐려서 화면에 든 한자만 글자로 그린다.
export const CRISP_ZOOM = 1.6;
export const ZOOM_MIN = 0.6;
export const ZOOM_MAX = 3.2;
// 한 칸에서 글자가 차지하는 몫
export const GLYPH = 0.78;

// 가장자리에서 흐려지는 정도. 정면이 1이다.
export function rimAlpha(z: number) {
  return smooth(RIM_FROM, RIM_TO, z);
}

export type Mode = "home" | "detail" | "graph";
export type Place = { cx: number; cy: number; R: number; a: number };

// 넓은 가로 화면은 구체가 왼쪽, 모달이 오른쪽이다. 그 밖은 구체가 위, 모달이 아래다. sphere.css와 같은 값이다.
export const SIDE_MIN_WIDTH = 900;
export const SIDE_PANEL_SHARE = 0.5;
export const SIDE_PANEL_MAX = 620;
export const PANEL_MARGIN = 16;
export const BOTTOM_SHEET_SHARE = 0.58;

export function isSide(w: number, h: number) {
  return w >= SIDE_MIN_WIDTH && w > h;
}

export function sidePanelWidth(w: number) {
  return Math.min(w * SIDE_PANEL_SHARE, SIDE_PANEL_MAX);
}

// 모드와 화면의 크기로 정하는 구의 자리
export function placement(mode: Mode, w: number, h: number): Place {
  const side = isSide(w, h);
  if (mode === "graph") {
    // 구체는 구석으로 작아진다. 넓은 화면은 왼쪽 아래(왼쪽 위에 메뉴가 있다), 그 밖은 오른쪽 위다.
    return side ? { cx: 110, cy: h - 110, R: 70, a: 0.45 } : { cx: w - 70, cy: 80, R: 44, a: 0.45 };
  }
  if (mode === "detail") {
    if (side) {
      const left = w - sidePanelWidth(w) - PANEL_MARGIN * 2;
      return { cx: left / 2 + PANEL_MARGIN, cy: h / 2, R: Math.min(left * 0.4, h * 0.4), a: 1 };
    }
    const top = h * (1 - BOTTOM_SHEET_SHARE);
    return { cx: w / 2, cy: top / 2 + 10, R: Math.min(w * 0.4, top * 0.42), a: 1 };
  }
  return { cx: w / 2, cy: h / 2, R: Math.min(w, h) * 0.4, a: 1 };
}

// 한자 한 칸의 크기(지름). 구의 넓이를 한자 수로 나눈 간격의 0.62다.
export function glyphBase(R: number, count: number) {
  return R * Math.sqrt(4 * Math.PI / Math.max(count, 1)) * 0.62;
}

// 끌어서 굴리기. 손가락이 움직인 만큼 구의 겉이 따라온다.
export function dragRotation(q: Quat, dx: number, dy: number, radius: number): Quat {
  const len = Math.hypot(dx, dy);
  const angle = len / radius;
  if (angle < 1e-6) return q;
  return qnorm(qmul(qaxis(-dy / len, dx / len, 0, angle), q));
}

// 한자 판의 칸. 2의 거듭제곱 크기의 판에 칸 크기를 맞춘다. 112면 4096 판에 36칸 × 36줄이다.
export function atlasGrid(count: number, maxSize: number) {
  const size = Math.min(4096, maxSize >= 4096 ? 4096 : 2048);
  const fit = Math.floor(size / Math.ceil(Math.sqrt(Math.max(count, 1))));
  const cell = Math.min(size === 4096 ? 112 : 56, fit);
  return { size, cell, cols: Math.floor(size / cell) };
}
