// WebGL로 구체의 한자를 한 번의 호출로 모두 그린다.
// 2D 캔버스로 글자를 하나씩 그리면 아이패드에서 버벅인다(시안에서 겪었다). GPU가 한 번에 그리게 한다.
// 선택 고리와 그래프, 확대 때의 글자는 위의 2D 캔버스에 그린다.
import { atlasGrid, DISTANCE, GLYPH, RIM_FROM, RIM_TO } from "./math";

const VERTEX = `
attribute vec3 aP; attribute vec2 aCorner; attribute vec2 aUV; attribute vec4 aCol;
uniform mat3 uM; uniform vec2 uC; uniform float uR; uniform float uSize; uniform float uD; uniform float uA; uniform float uDim; uniform vec2 uView;
uniform float uRimFrom; uniform float uRimTo;
varying vec2 vUV; varying vec4 vCol;
void main() {
  vec3 v = uM * aP;
  float s = uD / (uD - v.z);
  vec2 p = uC + v.xy * uR * s + aCorner * uSize * s;
  // 가운데가 또렷하고 가장자리로 갈수록 사라진다. 뒤쪽은 그리지 않는다.
  float a = smoothstep(uRimFrom, uRimTo, v.z);
  a *= mix(uDim, 1.0, aCol.a) * uA;
  vCol = vec4(aCol.rgb, a);
  vUV = aUV;
  // 보이지 않는 한자는 화면 밖으로 보내 그리기를 건너뛴다
  gl_Position = a < 0.004 ? vec4(2.0, 2.0, 2.0, 1.0) : vec4(p.x / uView.x * 2.0 - 1.0, 1.0 - p.y / uView.y * 2.0, 0.0, 1.0);
}`;

const FRAGMENT = `
precision mediump float; uniform sampler2D uT; varying vec2 vUV; varying vec4 vCol;
void main() { float t = texture2D(uT, vUV).a; gl_FragColor = vec4(vCol.rgb, 1.0) * (t * vCol.a); }`;

const UNIFORMS = ["uM", "uC", "uR", "uSize", "uD", "uA", "uDim", "uView", "uT", "uRimFrom", "uRimTo"] as const;
// 한자마다 네모 하나(삼각형 둘, 꼭짓점 여섯)
const CORNERS = [[-0.5, -0.5], [0.5, -0.5], [-0.5, 0.5], [-0.5, 0.5], [0.5, -0.5], [0.5, 0.5]];

export type Rgb = [number, number, number];

export function hexColor(value: string): Rgb {
  const match = /^#?([0-9a-f]{6})$/i.exec(value.trim());
  const n = match ? parseInt(match[1], 16) : 0xffffff;
  return [(n >> 16 & 255) / 255, (n >> 8 & 255) / 255, (n & 255) / 255];
}

export type GlRenderer = ReturnType<typeof createRenderer>;

// 쓸 수 없으면 null이다(맥 Chrome의 그래픽 가속을 끈 때 등). 그때는 2D 한자 판으로 그린다.
export function createRenderer(canvas: HTMLCanvasElement) {
  const g = canvas.getContext("webgl", { premultipliedAlpha: true, alpha: true, antialias: false });
  if (!g) return null;
  const shader = (type: number, source: string) => {
    const s = g.createShader(type)!;
    g.shaderSource(s, source);
    g.compileShader(s);
    if (!g.getShaderParameter(s, g.COMPILE_STATUS)) throw new Error(g.getShaderInfoLog(s) ?? "셰이더");
    return s;
  };
  const program = g.createProgram()!;
  g.attachShader(program, shader(g.VERTEX_SHADER, VERTEX));
  g.attachShader(program, shader(g.FRAGMENT_SHADER, FRAGMENT));
  g.linkProgram(program);
  if (!g.getProgramParameter(program, g.LINK_STATUS)) return null;
  g.useProgram(program);
  g.enable(g.BLEND);
  g.blendFunc(g.ONE, g.ONE_MINUS_SRC_ALPHA);
  const U = Object.fromEntries(UNIFORMS.map((name) => [name, g.getUniformLocation(program, name)])) as
    Record<typeof UNIFORMS[number], WebGLUniformLocation | null>;
  const buffers = new Map<string, WebGLBuffer>();
  const buffer = (name: string, data: Float32Array, size: number, usage: number) => {
    let b = buffers.get(name);
    if (!b) {
      b = g.createBuffer()!;
      buffers.set(name, b);
    }
    g.bindBuffer(g.ARRAY_BUFFER, b);
    g.bufferData(g.ARRAY_BUFFER, data, usage);
    const location = g.getAttribLocation(program, name);
    g.enableVertexAttribArray(location);
    g.vertexAttribPointer(location, size, g.FLOAT, false, 0, 0);
  };
  const texture = g.createTexture();
  const grid = atlasGrid(0, g.getParameter(g.MAX_TEXTURE_SIZE) as number);
  let count = 0;
  let colors = new Float32Array(0);

  return {
    get cell() { return grid.cell; },
    // 한자가 바뀌면 자리와 판을 다시 만든다
    setGlyphs(points: Float32Array, chars: readonly string[], font: string) {
      count = chars.length;
      Object.assign(grid, atlasGrid(count, g.getParameter(g.MAX_TEXTURE_SIZE) as number));
      const { size, cell, cols } = grid;
      const p = new Float32Array(count * 18), c = new Float32Array(count * 12), uv = new Float32Array(count * 12);
      for (let i = 0; i < count; i++) {
        const u0 = (i % cols) * cell / size, v0 = Math.floor(i / cols) * cell / size, du = cell / size;
        CORNERS.forEach(([cx, cy], k) => {
          p.set([points[i * 3], points[i * 3 + 1], points[i * 3 + 2]], (i * 6 + k) * 3);
          c.set([cx, cy], (i * 6 + k) * 2);
          uv.set([u0 + (cx + 0.5) * du, v0 + (cy + 0.5) * du], (i * 6 + k) * 2);
        });
      }
      buffer("aP", p, 3, g.STATIC_DRAW);
      buffer("aCorner", c, 2, g.STATIC_DRAW);
      buffer("aUV", uv, 2, g.STATIC_DRAW);
      colors = new Float32Array(count * 24);
      buffer("aCol", colors, 4, g.DYNAMIC_DRAW);

      // 흰 글자 판. 색은 꼭짓점마다 따로 준다(등록, 임시, 파랑).
      // 알파 한 채널만 둔다(RGBA의 1/4). 4096 캔버스를 한 번에 만들면 아이폰 사파리의 캔버스 한도에 걸릴 수 있어 띠로 나눠 올린다.
      g.bindTexture(g.TEXTURE_2D, texture);
      g.pixelStorei(g.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
      g.texImage2D(g.TEXTURE_2D, 0, g.ALPHA, size, size, 0, g.ALPHA, g.UNSIGNED_BYTE, null);
      const rows = Math.ceil(count / cols), band = 4;
      const strip = document.createElement("canvas");
      strip.width = size;
      strip.height = band * cell;
      const x = strip.getContext("2d")!;
      for (let r0 = 0; r0 < rows; r0 += band) {
        // 마지막 띠는 남은 줄만큼만 올린다. 칸을 줄였을 때 판의 아래를 넘지 않게 한다
        const height = Math.min(band, rows - r0) * cell;
        if (strip.height !== height) strip.height = height;
        x.clearRect(0, 0, strip.width, strip.height);
        x.fillStyle = "#fff";
        x.textAlign = "center";
        x.textBaseline = "middle";
        x.font = `${cell * GLYPH}px ${font}`;
        for (let i = r0 * cols; i < Math.min(count, (r0 + band) * cols); i++) {
          x.fillText(chars[i], (i % cols + 0.5) * cell, (Math.floor(i / cols) - r0 + 0.5) * cell);
        }
        g.texSubImage2D(g.TEXTURE_2D, 0, 0, r0 * cell, g.ALPHA, g.UNSIGNED_BYTE, strip);
      }
      g.generateMipmap(g.TEXTURE_2D);
      g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.LINEAR_MIPMAP_LINEAR);
      g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MAG_FILTER, g.LINEAR);
      g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE);
      g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE);
    },
    // 한자마다의 색. strong은 흐리게 하지 않는 것(고른 한자와 그 이웃)이다
    setColors(colorOf: (i: number) => { rgb: Rgb; strong: boolean }) {
      if (!count) return;
      for (let i = 0; i < count; i++) {
        const { rgb, strong } = colorOf(i);
        for (let v = 0; v < 6; v++) colors.set([rgb[0], rgb[1], rgb[2], strong ? 1 : 0], (i * 6 + v) * 4);
      }
      g.bindBuffer(g.ARRAY_BUFFER, buffers.get("aCol")!);
      g.bufferSubData(g.ARRAY_BUFFER, 0, colors);
    },
    clear() {
      g.viewport(0, 0, canvas.width, canvas.height);
      g.clearColor(0, 0, 0, 0);
      g.clear(g.COLOR_BUFFER_BIT);
    },
    draw({ m, cx, cy, R, base, alpha, dim, w, h }: {
      m: number[]; cx: number; cy: number; R: number; base: number; alpha: number; dim: number; w: number; h: number;
    }) {
      g.viewport(0, 0, canvas.width, canvas.height);
      g.clearColor(0, 0, 0, 0);
      g.clear(g.COLOR_BUFFER_BIT);
      if (!count) return;
      g.uniformMatrix3fv(U.uM, false, [m[0], m[3], m[6], m[1], m[4], m[7], m[2], m[5], m[8]]);
      g.uniform2f(U.uC, cx, cy);
      g.uniform1f(U.uR, R);
      g.uniform1f(U.uSize, base / GLYPH);
      g.uniform1f(U.uD, DISTANCE);
      g.uniform1f(U.uA, alpha);
      g.uniform1f(U.uDim, dim);
      g.uniform2f(U.uView, w, h);
      g.uniform1i(U.uT, 0);
      g.uniform1f(U.uRimFrom, RIM_FROM);
      g.uniform1f(U.uRimTo, RIM_TO);
      g.drawArrays(g.TRIANGLES, 0, count * 6);
    },
    lost() {
      return g.isContextLost();
    },
  };
}
