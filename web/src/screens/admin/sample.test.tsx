// 새로 넣기의 "샘플": 관문이 테스터 샘플을 줄 때만 단추가 있고, 고르면 그 글이 붙여넣기 상자에 들어간다.
// 명세 "v3 노트 넣기"의 "새로 넣기"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { submitNote } from "../../api/admin";
import { fetchSamples } from "../../api/gateway";
import { NewImportPanel, SamplePicker } from "./ImportTab";
import { formReducer, INITIAL_FORM, noteInput } from "./newImport";
import type { Form, FormAction } from "./newImport";

const SAMPLES = {
  samples: [
    { name: "JLPT N2 01", file: "JLPT N2 01.md", text: "快晴 かいせい 쾌청\n" },
    { name: "JLPT N1 01", file: "JLPT N1 01.md", text: "形態 けいたい 형태\n" },
  ],
  check_samples: [],
  source: "샘플: OpenJLPT 기반, CC BY-SA 4.0",
  guide: "/gw/practice/guide",
};

const CHECKS = [
  { name: "검수 N2 01", file: "검수 N2 01.md", text: "温宝 おんしつ 온실\n" },
  { name: "검수 N1 01", file: "검수 N1 01.md", text: "購人 こうにゅう 구입\n" },
];

const apply = (form: Form, ...actions: FormAction[]) => actions.reduce(formReducer, form);
const render = (node: React.ReactNode) =>
  renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>);

afterEach(() => vi.unstubAllGlobals());

describe("샘플 단추", () => {
  it("관문이 샘플을 줄 때만 글 붙여넣기 옆에 있다", () => {
    const form = { ...INITIAL_FORM, open: true };
    const panel = (samples: typeof SAMPLES | null) =>
      render(<NewImportPanel form={form} dispatch={() => {}} onRun={() => {}} onChoose={() => {}} samples={samples} />);
    const withSamples = panel(SAMPLES);
    expect(withSamples.indexOf("글 붙여넣기")).toBeLessThan(withSamples.indexOf(">샘플<"));
    expect(panel(null)).not.toContain(">샘플<");
  });

  it("목록에는 노트 이름과 출처 한 줄, 안내 문서 고리만 있다", () => {
    const html = render(<SamplePicker samples={SAMPLES} open onPick={() => {}} />);
    expect(html.indexOf("JLPT N2 01")).toBeLessThan(html.indexOf("JLPT N1 01"));
    expect(html).toContain("샘플: OpenJLPT 기반, CC BY-SA 4.0");
    expect(html).toContain('href="/gw/practice/guide"');
    expect(html).not.toContain("快晴");  // 글은 고른 뒤 붙여넣기 상자에서 본다
    expect(render(<SamplePicker samples={SAMPLES} open={false} onPick={() => {}} />)).toBe("");
    // 검수 샘플이 없으면 묶음 이름도 없다
    expect(html).not.toContain("검수 샘플");
  });

  it("검수 샘플이 있으면 \"샘플\"과 \"검수 샘플(오류 포함)\" 두 묶음이고, 검수 샘플 이름 옆에 틀린 곳이 있다고 적는다", () => {
    const html = render(<SamplePicker samples={{ ...SAMPLES, check_samples: CHECKS }} open onPick={() => {}} />);
    const at = (text: string) => html.indexOf(text);
    expect(at(">샘플<")).toBeGreaterThan(-1);
    expect(at(">샘플<")).toBeLessThan(at("JLPT N2 01"));
    expect(at("JLPT N1 01")).toBeLessThan(at("검수 샘플(오류 포함)"));
    expect(at("검수 샘플(오류 포함)")).toBeLessThan(at("검수 N2 01"));
    expect(html.split("일부러 틀린 곳이 있습니다").length - 1).toBe(2);  // 검수 샘플마다, 테스터 샘플에는 없다
    expect(html).not.toContain("温宝");  // 글(과 틀린 곳)은 고른 뒤 붙여넣기 상자에서 본다
    expect(html).toContain("샘플: OpenJLPT 기반, CC BY-SA 4.0");
    // 검수 샘플을 고르면 그 글과 파일 이름이 간다
    const form = apply({ ...INITIAL_FORM, open: true }, { type: "sample", file: CHECKS[0].file, text: CHECKS[0].text });
    expect(form.path === "paste" && form.text).toBe("温宝 おんしつ 온실\n");
    expect(noteInput(form)).toEqual({ kind: "paste", text: "温宝 おんしつ 온실\n", name: "검수 N2 01.md" });
  });

  it("고르면 붙여넣기 상자에 글이 들어가고 고칠 수 있으며, 넣기 이름은 샘플의 파일 이름이다", () => {
    const filePath = apply({ ...INITIAL_FORM, open: true }, { type: "path", path: "file" });
    const picked = apply(filePath, { type: "sample", file: "JLPT N2 01.md", text: "快晴 かいせい 쾌청\n" });
    expect(picked.path).toBe("paste");
    expect(picked.text).toBe("快晴 かいせい 쾌청\n");
    expect(noteInput(picked)).toEqual({ kind: "paste", text: "快晴 かいせい 쾌청\n", name: "JLPT N2 01.md" });
    // 한 글자라도 고치면 샘플이 아니다. 넣기 이름은 붙여넣은 글의 것으로 돌아가고, 다시 같은 글이 되어도 붙이지 않는다
    const edited = apply(picked, { type: "text", text: "快晴 かいせい 맑음\n" });
    expect(noteInput(edited)).toEqual({ kind: "paste", text: "快晴 かいせい 맑음\n" });
    expect(edited.sample).toBeNull();
    expect(apply(edited, { type: "text", text: "快晴 かいせい 쾌청\n" }).sample).toBeNull();
    // 통째로 바꿔도, 다 지우고 새로 써도 샘플이 아니다. 같은 글이 그대로 오면(다시 그리기) 샘플이다. 넣고 나면 놓는다
    expect(apply(picked, { type: "text", text: "오늘은 날씨가 좋다" }).sample).toBeNull();
    expect(apply(picked, { type: "text", text: "快晴 かいせい 쾌청\n" }).sample).toBe("JLPT N2 01.md");
    expect(apply(picked, { type: "text", text: "" }, { type: "text", text: "とっくに 벌써" }).sample).toBeNull();
    expect(apply(picked, { type: "queued" }).sample).toBeNull();
    expect(INITIAL_FORM.sample).toBeNull();
  });

  it("샘플의 글은 그 이름의 파일로 보낸다(붙여넣은 글은 그대로 text)", async () => {
    const sent: FormData[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) => {
      sent.push(init.body as FormData);
      return Response.json({ id: 1, status: "queued", position: 1, format: "vocab" }, { status: 201 });
    }));
    await submitNote({ kind: "paste", text: "快晴 かいせい 쾌청\n", name: "JLPT N2 01.md" }, "A");
    await submitNote({ kind: "paste", text: "とっくに 벌써" }, "A");
    const file = sent[0].get("file") as File;
    expect(file.name).toBe("JLPT N2 01.md");
    expect(await file.text()).toBe("快晴 かいせい 쾌청\n");
    expect(sent[0].get("text")).toBeNull();
    expect(sent[1].get("text")).toBe("とっくに 벌써");
    expect(sent[1].get("file")).toBeNull();
  });

  it("내 단어장이 아니면(8790, 데모) 샘플을 묻지도 않는다", async () => {
    const fetchMock = vi.fn(async () => Response.json(SAMPLES));
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("window", {});
    expect(await fetchSamples()).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
    vi.stubGlobal("window", { yomoriSpace: "demo" });  // 읽기 전용 데모에는 넣기가 없다
    expect(await fetchSamples()).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
    vi.stubGlobal("window", { yomoriSpace: "mine" });
    expect(await fetchSamples()).toEqual(SAMPLES);
    // 샘플이 없거나 이상한 답이면 단추가 없다
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ samples: [], source: "" })));
    expect(await fetchSamples()).toBeNull();
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ ...SAMPLES, guide: "https://evil.example/" })));
    expect((await fetchSamples())?.guide).toBeNull();
    // 검수 샘플만 있어도 단추가 있다. 모양이 틀린 것은 뺀다
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ samples: [], check_samples: [...CHECKS, { name: 1 }], source: "s" })));
    expect((await fetchSamples())?.check_samples).toEqual(CHECKS);
  });
});
