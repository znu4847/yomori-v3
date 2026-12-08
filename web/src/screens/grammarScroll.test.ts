import { describe, expect, it } from "vitest";
import { chipScrollLeft, placeAt, scrollTopForThumb, themeAt, thumbGeometry, tickOffsets } from "./grammarScroll";

// 스크롤 칸 600, 내용 3000, 길 600이면 손잡이는 600 × 600/3000 = 120이다.
const metrics = { scrollTop: 0, scrollHeight: 3000, clientHeight: 600 };

describe("손잡이", () => {
  it("길이는 보이는 몫이고 자리는 스크롤한 몫이다", () => {
    expect(thumbGeometry(metrics, 600)).toEqual({ visible: true, size: 120, offset: 0 });
    expect(thumbGeometry({ ...metrics, scrollTop: 1200 }, 600)).toEqual({ visible: true, size: 120, offset: 240 });
    expect(thumbGeometry({ ...metrics, scrollTop: 2400 }, 600)).toEqual({ visible: true, size: 120, offset: 480 });
  });

  it("아주 긴 내용에서도 잡을 만한 길이를 지킨다", () => {
    expect(thumbGeometry({ scrollTop: 0, scrollHeight: 60000, clientHeight: 600 }, 600)).toEqual({ visible: true, size: 36, offset: 0 });
    expect(thumbGeometry({ scrollTop: 59400, scrollHeight: 60000, clientHeight: 600 }, 600).offset).toBe(564);
    expect(thumbGeometry(metrics, 600, 200).size).toBe(200);
  });

  it("스크롤되지 않으면 없다", () => {
    expect(thumbGeometry({ scrollTop: 0, scrollHeight: 600, clientHeight: 600 }, 600).visible).toBe(false);
    // 반올림으로 생기는 1px 넘침은 스크롤이 아니다
    expect(thumbGeometry({ scrollTop: 0, scrollHeight: 601, clientHeight: 600 }, 600).visible).toBe(false);
    expect(thumbGeometry(metrics, 0).visible).toBe(false);
  });

  it("길이 손잡이의 최소 길이보다 짧으면 없다. 손잡이가 길을 다 채워 끌 수 없다", () => {
    expect(thumbGeometry(metrics, 36).visible).toBe(false);
    expect(thumbGeometry(metrics, 37).visible).toBe(true);
  });

  it("고무줄처럼 넘친 스크롤(아이폰)에도 길 밖으로 나가지 않는다", () => {
    expect(thumbGeometry({ ...metrics, scrollTop: -80 }, 600).offset).toBe(0);
    expect(thumbGeometry({ ...metrics, scrollTop: 2500 }, 600).offset).toBe(480);
  });
});

describe("끌기", () => {
  it("손잡이의 자리를 스크롤 위치로 바꾼다", () => {
    expect(scrollTopForThumb(0, 120, 600, metrics)).toBe(0);
    expect(scrollTopForThumb(240, 120, 600, metrics)).toBe(1200);
    expect(scrollTopForThumb(480, 120, 600, metrics)).toBe(2400);
  });

  it("길 밖으로 끌면 처음이나 끝이다", () => {
    expect(scrollTopForThumb(-50, 120, 600, metrics)).toBe(0);
    expect(scrollTopForThumb(900, 120, 600, metrics)).toBe(2400);
  });

  it("손잡이의 자리와 오간다", () => {
    const top = scrollTopForThumb(333, 120, 600, metrics);
    expect(thumbGeometry({ ...metrics, scrollTop: top }, 600).offset).toBeCloseTo(333);
  });

  it("움직일 자리가 없으면 처음이다", () => {
    expect(scrollTopForThumb(10, 600, 600, { ...metrics, scrollHeight: 600 })).toBe(0);
  });
});

describe("지금의 테마", () => {
  // 테마가 스크롤 칸 안에서 시작하는 자리
  const starts = [0, 500, 1400, 2600];

  it("맨 위에 와 있는 테마다", () => {
    expect(themeAt(starts, 0)).toBe(0);
    expect(themeAt(starts, 498)).toBe(0);
    expect(themeAt(starts, 500)).toBe(1);
    expect(themeAt(starts, 1500)).toBe(2);
    expect(themeAt(starts, 2400)).toBe(2);
  });

  it("첫 테마 앞이나 넘친 스크롤은 첫 테마다. 테마가 없으면 -1", () => {
    expect(themeAt([20, 500], 0)).toBe(0);
    expect(themeAt(starts, -60)).toBe(0);
    expect(themeAt([], 100)).toBe(-1);
  });

  it("반올림으로 1px 모자라도 그 테마다", () => {
    expect(themeAt(starts, 499.5)).toBe(1);
  });
});

describe("눈금", () => {
  it("손잡이의 가운데가 눈금에 오면 그 테마가 맨 위에 온다", () => {
    const starts = [0, 1200, 2400];
    expect(tickOffsets(starts, metrics, 600, 120)).toEqual([60, 300, 540]);
    for (const [index, tick] of tickOffsets(starts, metrics, 600, 120).entries()) {
      expect(scrollTopForThumb(tick - 60, 120, 600, metrics)).toBe(starts[index]);
    }
  });

  it("끝까지 스크롤해도 맨 위에 오지 못하는 테마는 끝에 둔다", () => {
    expect(tickOffsets([0, 2800], metrics, 600, 120)).toEqual([60, 540]);
  });
});

describe("지금의 테마(44)", () => {
  // 테마 셋이 0, 1000, 2000에서 시작하고 제목이 40px이다.
  const starts = [0, 1000, 2000];
  const heads = [40, 1040, 2040];

  it("맨 위의 테마와, 그 제목이 위로 사라졌는지", () => {
    expect(placeAt(starts, heads, 0)).toEqual({ theme: 0, headingGone: false });
    expect(placeAt(starts, heads, 39)).toEqual({ theme: 0, headingGone: true });
    expect(placeAt(starts, heads, 500)).toEqual({ theme: 0, headingGone: true });
    expect(placeAt(starts, heads, 1000)).toEqual({ theme: 1, headingGone: false });
    expect(placeAt(starts, heads, 1100)).toEqual({ theme: 1, headingGone: true });
    expect(placeAt([], [], 100)).toEqual({ theme: -1, headingGone: false });
  });

  it("테마는 말풍선의 themeAt과 같다", () => {
    for (const top of [0, 999, 1000, 1500, 2600]) expect(placeAt(starts, heads, top).theme).toBe(themeAt(starts, top));
  });
});

describe("목차 가로 밀기(44)", () => {
  // 목차 칸은 화면에서 0~375이고 알약의 자리도 화면에서 잰다. 여백은 16이다.
  it("보이는 알약이면 밀지 않는다", () => {
    expect(chipScrollLeft({ scrollLeft: 0, left: 0, right: 375 }, { left: 100, right: 180 }, 16)).toBeNull();
  });

  it("오른쪽으로 넘친 알약은 오른쪽 끝에, 왼쪽으로 넘친 알약은 왼쪽 끝에 여백을 두고 오게 민다", () => {
    expect(chipScrollLeft({ scrollLeft: 0, left: 0, right: 375 }, { left: 400, right: 480 }, 16)).toBe(121);
    expect(chipScrollLeft({ scrollLeft: 300, left: 0, right: 375 }, { left: -50, right: 30 }, 16)).toBe(234);
    expect(chipScrollLeft({ scrollLeft: 10, left: 0, right: 375 }, { left: -50, right: 30 }, 16)).toBe(0);
  });
});
