// 문법 페이지의 스크롤 위치 표시(43)의 셈. 화면과 떼어 시험한다. specs/screens/grammar.md
// 길(track)은 스크롤 칸 오른쪽의 세로 띠이고, 손잡이(thumb)는 그 위에서 보이는 몫만큼의 길이로 스크롤을 따라간다.

export type ScrollMetrics = { scrollTop: number; scrollHeight: number; clientHeight: number };
export type Thumb = { visible: boolean; size: number; offset: number };

// 아주 긴 노트에서도 손가락으로 잡을 만한 손잡이의 길이
export const MIN_THUMB = 36;

const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));

function scrollRange({ scrollHeight, clientHeight }: ScrollMetrics) {
  return scrollHeight - clientHeight;
}

// 손잡이의 길이와 길 위의 자리. 스크롤되지 않으면(반올림의 1px 넘침도) 보이지 않는다. 길이 손잡이의 최소 길이보다
// 짧아도(머리가 화면을 거의 다 차지할 때) 끌 자리가 없으니 보이지 않는다.
// 아이폰의 고무줄 스크롤(음수나 끝을 넘는 scrollTop)에도 길 밖으로 나가지 않는다.
export function thumbGeometry(metrics: ScrollMetrics, track: number, minThumb = MIN_THUMB): Thumb {
  const range = scrollRange(metrics);
  if (range <= 1 || track <= minThumb) return { visible: false, size: 0, offset: 0 };
  const size = Math.min(track, Math.max(minThumb, track * metrics.clientHeight / metrics.scrollHeight));
  const offset = (track - size) * clamp(metrics.scrollTop / range, 0, 1);
  return { visible: true, size, offset };
}

// 손잡이를 길 위의 offset에 두었을 때의 스크롤 위치. 끌기와 길 누르기가 쓴다. 길 밖이면 처음이나 끝이다.
export function scrollTopForThumb(offset: number, size: number, track: number, metrics: ScrollMetrics): number {
  const room = track - size;
  const range = scrollRange(metrics);
  if (room <= 0 || range <= 0) return 0;
  return clamp(offset / room, 0, 1) * range;
}

// scrollTop에서 맨 위에 와 있는 테마의 차례. starts는 테마가 스크롤 칸의 내용 안에서 시작하는 자리(오름차순)다.
// 첫 테마 앞이면 첫 테마, 테마가 없으면 -1. slack은 반올림으로 모자란 1px를 받는다.
export function themeAt(starts: number[], scrollTop: number, slack = 1): number {
  if (starts.length === 0) return -1;
  let found = 0;
  starts.forEach((start, index) => {
    if (start <= scrollTop + slack) found = index;
  });
  return found;
}

// 테마마다 길 위의 눈금 자리. 손잡이의 가운데가 눈금에 오면 그 테마가 맨 위에 온다.
// 끝까지 스크롤해도 맨 위에 오지 못하는 테마는 끝에 모인다.
export function tickOffsets(starts: number[], metrics: ScrollMetrics, track: number, size: number): number[] {
  const room = Math.max(0, track - size);
  const range = scrollRange(metrics);
  return starts.map((start) => (range > 0 ? room * clamp(start / range, 0, 1) : 0) + size / 2);
}

export type Place = { theme: number; headingGone: boolean };

// 지금의 테마(44). 테마는 themeAt과 같고(말풍선과 띠가 늘 같다), headingGone은 그 테마의 제목이 스크롤 칸의
// 위로 다 사라졌는가다. heads는 테마마다 제목의 아래끝 자리(내용 안에서)다.
export function placeAt(starts: number[], heads: number[], scrollTop: number, slack = 1): Place {
  const theme = themeAt(starts, scrollTop, slack);
  if (theme < 0) return { theme, headingGone: false };
  return { theme, headingGone: scrollTop >= (heads[theme] ?? starts[theme]) - slack };
}

// 가로로 밀리는 목차에서 알약이 보이게 하는 목차의 scrollLeft. 이미 보이면 null이다. 자리는 모두 화면에서 잰 것이다.
export function chipScrollLeft(
  strip: { scrollLeft: number; left: number; right: number },
  chip: { left: number; right: number },
  margin: number,
): number | null {
  if (chip.left >= strip.left && chip.right <= strip.right) return null;
  const shift = chip.right > strip.right ? chip.right - (strip.right - margin) : chip.left - (strip.left + margin);
  return Math.max(0, strip.scrollLeft + shift);
}
