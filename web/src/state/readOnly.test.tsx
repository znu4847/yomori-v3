// 공개 데모(읽기 전용)에서 쓰기 조작이 보이지 않는가. 명세 "v3 개요"의 "공개 데모"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { importListKey } from "../api/admin";
import type { Sample } from "../api/experiment";
import type { Fix } from "../api/fixes";
import { ReviewBanner } from "../parts/Feedback";
import { ReviewBand } from "../parts/ReviewBand";
import { ImportTab } from "../screens/admin/ImportTab";
import { INITIAL_FORM } from "../screens/admin/newImport";
import { WaitingView } from "../screens/admin/RunTab";
import { AgentLayout, SampleList } from "../screens/AgentPage";
import { AppProvider } from "./app";
import { READ_ONLY_NOTICE, ReadOnlyFrame } from "./readOnly";

function render(node: ReactNode, readOnly: boolean) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  client.setQueryData(importListKey, { items: [] });
  return renderToStaticMarkup(<QueryClientProvider client={client}><AppProvider>
    <ReadOnlyFrame readOnly={readOnly}>{node}</ReadOnlyFrame>
  </AppProvider></QueryClientProvider>);
}

const fixes: Fix[] = [
  {
    id: 1, kind: "word", word: { id: 49, surface: "波及", reading: "がきゅう" }, kanji: null, field: "읽기",
    current: "がきゅう", suggestion: "はきゅう", reason: "사전의 읽기: はきゅう", found_by: "코드", status: "대기", fixable: true,
  },
  {
    id: 2, kind: "word", word: { id: 50, surface: "串", reading: "くし" }, kanji: null, field: "그 밖",
    current: null, suggestion: null, reason: "읽기 종류를 확신하지 못했다", found_by: "에이전트", status: "대기", fixable: false,
  },
];

const sample: Sample = {
  run_id: 3, mode: "B", finished: true,
  fix: [{ target_id: 1, label: "波及 がきゅう", field: "읽기", current: "がきゅう", suggestion: "はきゅう",
    reason: "사전", found_by: "코드", verdict: "맞음" }],
  relation: [{ target_id: 2, label: "牛舎 ↔ 牛小屋", kind: "동의어", note: null, verdict: null }],
  example: [],
};

describe("공개 데모의 알림", () => {
  it("읽기 전용이면 맨 위에 알림을 둔다", () => {
    expect(render(<p>본문</p>, true)).toContain(`<p class="read-only-notice">${READ_ONLY_NOTICE}</p>`);
    expect(READ_ONLY_NOTICE).toBe("공개 데모 · 읽기 전용");
  });

  it("아니면 알림이 없고 틀은 같다", () => {
    const html = render(<p>본문</p>, false);
    expect(html).not.toContain("read-only-notice");
    expect(html).toContain('<div class="app-shell"><div class="app-body"><p>본문</p></div></div>');
  });
});

describe("읽기 전용의 쓰기 조작", () => {
  it("확인 띠는 제안을 글로 보이고 고침, 맞음, 고칠 값 칸이 없다", () => {
    const html = render(<ReviewBand fixes={fixes} />, true);
    expect(html).toContain("확인 필요 2");
    expect(html).toContain("はきゅう");
    expect(html).toContain("사전의 읽기: ");
    expect(html).not.toContain("<input");
    expect(html).not.toContain("<button");
    expect(html).not.toContain("<span>고침</span>");
    expect(html).not.toContain("<span>맞음</span>");
    // 읽기 전용이 아니면 그대로다
    const writable = render(<ReviewBand fixes={fixes} />, false);
    expect(writable).toContain("<input");
    expect(writable.match(/<span>맞음<\/span>/g)).toHaveLength(2);
  });

  it("후보 없는 확인 표시에 맞음이 없다", () => {
    const html = render(<ReviewBanner note="관리에서 켰다" pending={false} error={null} confirm={() => {}} />, true);
    expect(html).toContain("관리에서 켰다");
    expect(html).not.toContain("<button");
    expect(render(<ReviewBanner note={null} pending={false} error={null} confirm={() => {}} />, false)).toContain("<span>맞음</span>");
  });

  it("관리 > 노트 넣기에 새로 넣기가 없다(열어 둔 입력도 보이지 않는다)", () => {
    for (const open of [false, true]) {
      const html = render(<ImportTab form={{ ...INITIAL_FORM, open }} dispatch={() => {}} onOpen={() => {}} />, true);
      expect(html).toContain("넣기 목록");
      expect(html).not.toContain("새로 넣기");
      expect(html).not.toContain("<textarea");
      expect(html).not.toContain("<button");
    }
    expect(render(<ImportTab form={INITIAL_FORM} dispatch={() => {}} onOpen={() => {}} />, false)).toContain("새로 넣기");
  });

  it("대기 중인 넣기에 취소가 없다", () => {
    const html = render(<WaitingView position={1} canceled={false} pending={false} error={null} onCancel={() => {}} />, true);
    expect(html).toContain("대기 1번째");
    expect(html).not.toContain("<button");
  });

  it("에이전트 비교에 가져오기가 없고, 판정은 한 것만 글로 보인다", () => {
    const html = render(<AgentLayout importer={null} compare={<p>표</p>}
      judge={<SampleList sample={sample} pending={null} error={null} onJudge={() => {}} />} />, true);
    expect(html).not.toContain("가져오기");
    expect(html).toContain("<p>표</p>");
    expect(html).not.toContain("<button");
    expect(html).toContain('<p class="agent-verdict-read">맞음</p>');
    expect(html).toContain('<p class="agent-verdict-read">판정 안 함</p>');
    const writable = render(<SampleList sample={sample} pending={null} error={null} onJudge={() => {}} />, false);
    expect(writable.match(/agent-verdict"|agent-verdict right"/g)).toHaveLength(6);
  });
});
