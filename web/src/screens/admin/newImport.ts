// "새로 넣기"의 상태. 파일 고르기와 글 붙여넣기 중 하나, 방식, 서버의 판별(형식 확인, 거절).
// 화면 없이 시험하려고 상태 바꾸기를 여기에 모았다. 명세 "관리"의 "새로 넣기"
import type { ImportMode, ModeNames, NoteFormat, NoteInput, Probabilities } from "../../api/admin";
import { modeText } from "./importList";

// 넣는 사람이 고르는 방식은 셋이다. 에이전트를 고르면 형식 판별로 워크플로가 정해진다(서버의 정해진 표)
export const MODES: ImportMode[] = ["v2", "A", "agent"];
// 워크플로를 직접 고르기. 관리자의 실험용이라 관리자에게만 보인다. 형식에 맞지 않으면 서버가 거절한다
export const DIRECT_MODES: ImportMode[] = ["B", "C"];
const directMode = (mode: ImportMode) => DIRECT_MODES.includes(mode);
// 에이전트를 골랐는데 사람이 형식을 고르기를 기다리는 초안. 서버 이름표(`GET /api/modes`)의 이 코드에 이름과 설명이 있다.
// 워크플로는 형식을 고를 때 함께 정해진다
export const AGENT_WAITING = "agent_waiting";
export const FORMATS: NoteFormat[] = ["vocab", "expression", "kanji_card"];

export const FILE_HINT = "파일은 .md, .txt만 넣을 수 있습니다.";
// 명세 "v3 워크플로" 1. 읽기: 표기에 한자가 없는 단어와 표현은 넣지 않는다. 넣기 전에 미리 알린다
export const KANJI_ONLY = "v3에서는 표기에 한자가 들어간 단어와 표현만 등록할 수 있습니다.";
// 직접 고른 워크플로가 그 형식을 받지 않을 때. name은 방식의 화면 이름(이름표를 받기 전에는 코드)
export const bOnly = (name: string) => `${name} 방식은 한자 카드에만 쓸 수 있습니다.`;
export const cOnly = (name: string) => `${name} 방식은 어휘와 표현 노트에만 쓸 수 있습니다.`;

// 직접 고른 워크플로가 그 형식을 받는가. 카드 에이전트(B)는 한자 카드만, 단어 에이전트(C)는 어휘와 표현만 받는다
export function fits(mode: ImportMode, format: NoteFormat): boolean {
  if (mode === "B") return format === "kanji_card";
  if (mode === "C") return format !== "kanji_card";
  return true;
}
export const NOT_UTF8 = "UTF-8로 저장한 파일만 넣을 수 있습니다.";
export const DRAFT_GONE = "형식을 묻던 초안이 지났습니다. 다시 실행해 주십시오.";

// 한 번에 넣는 노트의 상한. 서버의 YOMORI_NOTE_MAX_BYTES(기본 262144)와 같게 둔다. 넘으면 서버는 413 too_large다
export const NOTE_MAX_BYTES = 262_144;
export const TOO_LARGE = `노트가 너무 큽니다. ${NOTE_MAX_BYTES / 1024}KB까지 넣을 수 있습니다.`;

const encoder = new TextEncoder();
const BOM = [0xef, 0xbb, 0xbf];

// 노트의 크기. 서버(note_size)와 같이 UTF-8 바이트이고 줄바꿈(CRLF)은 LF로 센다
export function noteSize(text: string): number {
  return encoder.encode(text.replace(/\r\n/g, "\n")).length;
}

// 붙여넣은 글의 문제. 비었으면 까닭 없이 실행만 끈다(null이 아닌 "")
export function pasteProblem(text: string): string | null {
  if (!text.trim()) return "";
  return noteSize(text) > NOTE_MAX_BYTES ? TOO_LARGE : null;
}

const withoutBom = (bytes: Uint8Array) => BOM.every((byte, index) => bytes[index] === byte) ? bytes.subarray(BOM.length) : bytes;

// 파일의 크기 문제. file.size는 앞의 BOM과 CRLF까지 세서 서버의 크기보다 클 수만 있다. 그래서 상한 안이면 읽지 않고,
// 넘으면 서버와 같이 BOM을 빼고 줄바꿈을 LF로 세어 다시 잰다. 그래도 두 배를 넘으면 서버처럼 읽지 않고 거절한다
export function fileSizeProblem(size: number, bytes: () => Uint8Array): string | null {
  if (size <= NOTE_MAX_BYTES) return null;
  if (size > 2 * NOTE_MAX_BYTES + BOM.length) return TOO_LARGE;
  const body = withoutBom(bytes());
  if (body.length > 2 * NOTE_MAX_BYTES) return TOO_LARGE;
  return noteSize(new TextDecoder("utf-8", { ignoreBOM: true }).decode(body)) > NOTE_MAX_BYTES ? TOO_LARGE : null;
}

export function extensionProblem(name: string): string | null {
  return /\.(md|txt)$/i.test(name) ? null : FILE_HINT;
}

export function utf8Problem(bytes: Uint8Array): string | null {
  try {
    new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    return null;
  } catch {
    return NOT_UTF8;
  }
}

// 고른 파일의 문제. 확장자, 크기, 내용이 UTF-8인지 서버와 같은 차례로 본다(상한의 두 배를 넘는 파일은 읽지 않는다)
export async function fileProblem(file: File): Promise<string | null> {
  const extension = extensionProblem(file.name);
  if (extension) return extension;
  if (file.size > 2 * NOTE_MAX_BYTES + BOM.length) return TOO_LARGE;
  const bytes = new Uint8Array(await file.arrayBuffer());
  return fileSizeProblem(file.size, () => bytes) ?? utf8Problem(bytes);
}

// 요청 키. "실행" 한 번에 하나 만들고, 답을 받지 못해 다시 보낼 때는 같은 키를 쓴다(서버가 처음 것을 준다).
// randomUUID는 안전한 곳(https, localhost)에서만 있어 다른 기기의 http 주소에서는 getRandomValues로 만든다
export function newRequestKey(source: Partial<Pick<Crypto, "randomUUID" | "getRandomValues">> | undefined = globalThis.crypto): string {
  if (typeof source?.randomUUID === "function") return source.randomUUID();
  if (typeof source?.getRandomValues === "function") {
    const bytes = source.getRandomValues(new Uint8Array(16));
    return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  }
  return Date.now().toString(36) + "-" + Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2);
}

// 답을 받지 못한 실패(연결이 끊김, 서버 오류 5xx)인가. 그러면 서버에 넣기가 생겼을 수 있어 같은 키로 다시 보낸다
export function unanswered(status: number): boolean {
  return status === 0 || status >= 500;
}

export type Path = "file" | "paste";

export type Phase =
  | { kind: "idle" }
  | { kind: "sending" }
  // 형식을 묻는다. choosing은 고른 형식을 등록하는 중이다(그동안 단추를 막는다)
  | { kind: "ask"; draft: string; probabilities: Probabilities | null; choosing: NoteFormat | null; error: string | null }
  // 넣지 않았다. code는 거절한 쪽(no_japanese: 코드, not_study_note: jev, no_items와 not_word_lines: 읽기)
  | { kind: "reject"; code: Rejection; message: string }
  | { kind: "error"; message: string };

export type Form = {
  open: boolean;
  path: Path;
  text: string;
  file: File | null;
  // 파일을 읽어 보는 중이면 checking
  checking: boolean;
  fileProblem: string | null;
  mode: ImportMode;
  // 이 글의 형식에는 쓸 수 없는, 직접 고른 워크플로(B나 C). 넣을 글이 바뀌면 풀린다
  unfit: ImportMode | null;
  phase: Phase;
  // 고른 샘플의 파일 이름(JLPT N2 01.md)과 그 글. 글은 붙여넣기 상자에 들어가고 고칠 수 있다. 상자의 글이 샘플의
  // 글 그대로일 때만 샘플이고 넣기 이름이 된다. 한 글자라도 달라지면 놓는다(다시 같아져도 다시 붙이지 않는다)
  sample: string | null;
  sampleText: string | null;
  // 이 실행의 요청 키. 답을 받지 못한 실패 뒤에만 남아 다시 실행에 쓰이고, 답을 받거나 넣을 것·방식이 바뀌면 지운다
  requestKey: string | null;
};

export const INITIAL_FORM: Form = {
  open: false, path: "paste", text: "", file: null, checking: false, fileProblem: null,
  mode: "v2", unfit: null, phase: { kind: "idle" }, requestKey: null, sample: null, sampleText: null,
};

export type FormAction =
  | { type: "toggle"; open: boolean }
  | { type: "path"; path: Path }
  | { type: "text"; text: string }
  // 샘플을 골랐다: 붙여넣기 상자를 열고 그 글을 넣는다
  | { type: "sample"; file: string; text: string }
  | { type: "file"; file: File | null }
  | { type: "fileChecked"; file: File; problem: string | null }
  | { type: "mode"; mode: ImportMode }
  | { type: "send"; key: string }
  | { type: "queued" }
  | { type: "ask"; draft: string; probabilities: Probabilities | null }
  | { type: "choose"; format: NoteFormat }
  // unfit: 고른 워크플로로는 그 형식을 넣을 수 없다고 서버가 답했다(mode_not_allowed). 물음은 그대로 두고 방식을 다시 고르게 한다
  | { type: "chooseFailed"; message: string; unfit?: boolean }
  | { type: "reject"; code: Rejection; message: string }
  // 형식을 묻던 초안이 서버에서 지났다(404). 물음을 닫고 입력은 남긴 채 다시 실행하게 한다
  | { type: "draftGone" }
  // retry: 답을 받지 못했다(unanswered). 다시 실행에 같은 요청 키를 쓴다
  | { type: "failed"; code: string; message: string; retry?: boolean };

const IDLE: Phase = { kind: "idle" };

// 넣을 글이 바뀌면 앞의 판별은 버린다
const fresh = (form: Form): Form => ({ ...form, unfit: null, phase: IDLE, requestKey: null });

export function formReducer(form: Form, action: FormAction): Form {
  switch (action.type) {
    case "toggle":
      return { ...form, open: action.open };
    case "path":
      if (inputLocked(form)) return form;
      return form.path === action.path ? form : fresh({ ...form, path: action.path });
    case "text":
      if (inputLocked(form)) return form;
    {
      // 샘플의 글에서 달라지면 샘플이 아니다. 넣기 이름은 붙여넣은 글의 것으로 돌아간다
      const still = form.sample !== null && action.text === form.sampleText;
      return fresh({ ...form, text: action.text, sample: still ? form.sample : null, sampleText: still ? form.sampleText : null });
    }
    case "sample":
      if (inputLocked(form)) return form;
      return fresh({ ...form, path: "paste", text: action.text, sample: action.file, sampleText: action.text });
    case "file":
      if (inputLocked(form)) return form;
      return fresh({ ...form, path: "file", file: action.file, checking: action.file !== null, fileProblem: null });
    case "fileChecked":
      return action.file === form.file ? { ...form, checking: false, fileProblem: action.problem } : form;
    case "mode":
      // 보내는 동안에는 바꾸지 못한다(바꾸면 요청 키가 지워져 다시 실행이 같은 넣기를 또 만든다).
      // 이 글에 쓸 수 없는 워크플로는 고르지 못한다
      if (inputLocked(form) || action.mode === form.unfit) return form;
      return form.mode === action.mode ? form : { ...form, mode: action.mode, requestKey: null };
    case "send":
      return { ...form, phase: { kind: "sending" }, requestKey: action.key };
    case "queued":
      // 줄에 들어갔다. 같은 글을 두 번 넣지 않게 입력을 비운다
      return { ...form, text: "", file: null, checking: false, fileProblem: null, unfit: null, phase: IDLE, requestKey: null, sample: null, sampleText: null };
    case "ask":
      return { ...form, requestKey: null, phase: { kind: "ask", draft: action.draft, probabilities: action.probabilities, choosing: null, error: null } };
    case "choose": {
      const phase = form.phase;
      if (phase.kind !== "ask" || phase.choosing !== null) return form;
      // 직접 고른 워크플로가 그 형식을 받지 않으면 방식을 바꾸지 않고 다시 고르게 한다
      if (!fits(form.mode, action.format)) return { ...form, unfit: form.mode };
      return { ...form, phase: { ...phase, choosing: action.format, error: null } };
    }
    case "chooseFailed":
      if (form.phase.kind !== "ask") return form;
      return action.unfit && directMode(form.mode)
        ? { ...form, unfit: form.mode, phase: { ...form.phase, choosing: null, error: null } }
        : { ...form, phase: { ...form.phase, choosing: null, error: action.message } };
    case "reject":
      return { ...form, requestKey: null, phase: { kind: "reject", code: action.code, message: action.message } };
    case "draftGone":
      return form.phase.kind === "ask" ? { ...form, phase: { kind: "error", message: DRAFT_GONE } } : form;
    case "failed":
      // 직접 고른 워크플로가 이 글의 형식에 맞지 않는다. 다른 방식을 거절한 것(관문의 실습 제한 등)은 까닭을 그대로 보인다
      if (action.code === "mode_not_allowed" && directMode(form.mode)) return { ...form, unfit: form.mode, phase: IDLE, requestKey: null };
      return { ...form, phase: { kind: "error", message: action.message }, requestKey: action.retry ? form.requestKey : null };
  }
}

// 넣을 것. 없거나 쓸 수 없으면 null
export function noteInput(form: Form): NoteInput | null {
  if (form.path === "paste") {
    if (pasteProblem(form.text) !== null) return null;
    return form.sample ? { kind: "paste", text: form.text, name: form.sample } : { kind: "paste", text: form.text };
  }
  if (!form.file || form.checking || form.fileProblem) return null;
  return { kind: "file", file: form.file };
}

export const modeBlocked = (form: Form) => form.unfit !== null && form.mode === form.unfit;
export const unfitText = (form: Form, modes?: ModeNames) =>
  form.unfit === "C" ? cOnly(modeText("C", modes)) : form.unfit === "B" ? bOnly(modeText("B", modes)) : null;

// 보내거나 형식을 등록하는 동안에는 넣을 것과 방식을 바꾸지 못한다. 바꾸면 앞의 답이 새 입력에 붙는다
export function inputLocked(form: Form): boolean {
  return form.phase.kind === "sending" || (form.phase.kind === "ask" && form.phase.choosing !== null);
}

export function canRun(form: Form): boolean {
  return noteInput(form) !== null && !modeBlocked(form)
    && form.phase.kind !== "sending" && form.phase.kind !== "ask";
}

// 형식 단추를 누르면 서버에 보내는가. 등록 중이거나 직접 고른 워크플로가 그 형식을 받지 않으면 보내지 않는다
export function willRegister(form: Form, format: NoteFormat): boolean {
  return form.phase.kind === "ask" && form.phase.choosing === null && fits(form.mode, format);
}

// 넣기 전에 거절한 까닭. 명세 "v3 워크플로"의 "학습 노트가 아닌 입력은 넣지 않는다"
// 일본어(가나나 한자)가 없는 글은 코드, 학습 노트가 아니라고 본 것은 jev, 형식은 맞는데 읽은 항목이 없거나
// 단어/읽기/뜻 꼴의 줄이 없는 것은 읽기(파서)다
export const REJECT_TAGS = {
  no_japanese: "코드 · 거절", not_study_note: "jev · 거절", no_items: "읽기 · 거절", not_word_lines: "읽기 · 거절",
} as const;
export type Rejection = keyof typeof REJECT_TAGS;
export const isRejection = (code: string): code is Rejection => Object.hasOwn(REJECT_TAGS, code);

export function probabilityText(value: number | undefined): string | null {
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(2) : null;
}
