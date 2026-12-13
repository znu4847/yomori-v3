// "새로 넣기"의 상태. 파일 고르기와 글 붙여넣기 중 하나, 방식, 서버의 판별(형식 확인, 거절).
// 화면 없이 시험하려고 상태 바꾸기를 여기에 모았다. 명세 "관리"의 "새로 넣기"
import type { ImportMode, NoteFormat, NoteInput, Probabilities } from "../../api/admin";

export const MODES: ImportMode[] = ["v2", "A", "B"];
export const FORMATS: NoteFormat[] = ["vocab", "expression", "kanji_card"];

export const FILE_HINT = "파일은 .md, .txt만 가능해요.";
export const B_ONLY = "B는 한자 카드에만 쓸 수 있어요.";
export const NOT_UTF8 = "UTF-8로 저장한 파일만 넣을 수 있어요.";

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

// 고른 파일의 문제. 확장자를 먼저 보고, 맞으면 내용이 UTF-8인지 본다
export async function fileProblem(file: File): Promise<string | null> {
  return extensionProblem(file.name) ?? utf8Problem(new Uint8Array(await file.arrayBuffer()));
}

export type Path = "file" | "paste";

export type Phase =
  | { kind: "idle" }
  | { kind: "sending" }
  // 형식을 묻는다. choosing은 고른 형식을 등록하는 중이다(그동안 단추를 막는다)
  | { kind: "ask"; draft: string; probabilities: Probabilities | null; choosing: NoteFormat | null; error: string | null }
  | { kind: "reject"; message: string }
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
  // 판별이 한자 카드가 아니어서 B를 쓸 수 없다. 넣을 글이 바뀌면 풀린다
  noB: boolean;
  phase: Phase;
};

export const INITIAL_FORM: Form = {
  open: false, path: "paste", text: "", file: null, checking: false, fileProblem: null,
  mode: "v2", noB: false, phase: { kind: "idle" },
};

export type FormAction =
  | { type: "toggle"; open: boolean }
  | { type: "path"; path: Path }
  | { type: "text"; text: string }
  | { type: "file"; file: File | null }
  | { type: "fileChecked"; file: File; problem: string | null }
  | { type: "mode"; mode: ImportMode }
  | { type: "send" }
  | { type: "queued" }
  | { type: "ask"; draft: string; probabilities: Probabilities | null }
  | { type: "choose"; format: NoteFormat }
  // noB: B로는 그 형식을 넣을 수 없다고 서버가 답했다(mode_not_allowed). 물음은 그대로 두고 방식을 다시 고르게 한다
  | { type: "chooseFailed"; message: string; noB?: boolean }
  | { type: "reject"; message: string }
  | { type: "failed"; code: string; message: string };

const IDLE: Phase = { kind: "idle" };

// 넣을 글이 바뀌면 앞의 판별은 버린다
const fresh = (form: Form): Form => ({ ...form, noB: false, phase: IDLE });

export function formReducer(form: Form, action: FormAction): Form {
  switch (action.type) {
    case "toggle":
      return { ...form, open: action.open };
    case "path":
      if (inputLocked(form)) return form;
      return form.path === action.path ? form : fresh({ ...form, path: action.path });
    case "text":
      if (inputLocked(form)) return form;
      return fresh({ ...form, text: action.text });
    case "file":
      if (inputLocked(form)) return form;
      return fresh({ ...form, path: "file", file: action.file, checking: action.file !== null, fileProblem: null });
    case "fileChecked":
      return action.file === form.file ? { ...form, checking: false, fileProblem: action.problem } : form;
    case "mode":
      // B를 쓸 수 없으면 B는 고르지 못한다. 다른 방식은 언제든 고른다
      if (action.mode === "B" && form.noB) return form;
      return { ...form, mode: action.mode };
    case "send":
      return { ...form, phase: { kind: "sending" } };
    case "queued":
      // 줄에 들어갔다. 같은 글을 두 번 넣지 않게 입력을 비운다
      return { ...form, text: "", file: null, checking: false, fileProblem: null, noB: false, phase: IDLE };
    case "ask":
      return { ...form, phase: { kind: "ask", draft: action.draft, probabilities: action.probabilities, choosing: null, error: null } };
    case "choose": {
      const phase = form.phase;
      if (phase.kind !== "ask" || phase.choosing !== null) return form;
      // B를 골랐는데 한자 카드가 아니면 방식을 바꾸지 않고 다시 고르게 한다
      if (form.mode === "B" && action.format !== "kanji_card") return { ...form, noB: true };
      return { ...form, phase: { ...phase, choosing: action.format, error: null } };
    }
    case "chooseFailed":
      if (form.phase.kind !== "ask") return form;
      return action.noB
        ? { ...form, noB: true, phase: { ...form.phase, choosing: null, error: null } }
        : { ...form, phase: { ...form.phase, choosing: null, error: action.message } };
    case "reject":
      return { ...form, phase: { kind: "reject", message: action.message } };
    case "failed":
      if (action.code === "mode_not_allowed") return { ...form, noB: true, phase: IDLE };
      return { ...form, phase: { kind: "error", message: action.message } };
  }
}

// 넣을 것. 없거나 쓸 수 없으면 null
export function noteInput(form: Form): NoteInput | null {
  if (form.path === "paste") return form.text.trim() ? { kind: "paste", text: form.text } : null;
  if (!form.file || form.checking || form.fileProblem) return null;
  return { kind: "file", file: form.file };
}

export const modeBlocked = (form: Form) => form.mode === "B" && form.noB;

// 보내거나 형식을 등록하는 동안에는 넣을 것을 바꾸지 못한다. 바꾸면 앞의 답이 새 입력에 붙는다
export function inputLocked(form: Form): boolean {
  return form.phase.kind === "sending" || (form.phase.kind === "ask" && form.phase.choosing !== null);
}

export function canRun(form: Form): boolean {
  return noteInput(form) !== null && !modeBlocked(form)
    && form.phase.kind !== "sending" && form.phase.kind !== "ask";
}

// 형식 단추를 누르면 서버에 보내는가. 등록 중이거나 B 제한에 걸리면 보내지 않는다
export function willRegister(form: Form, format: NoteFormat): boolean {
  return form.phase.kind === "ask" && form.phase.choosing === null && !(form.mode === "B" && format !== "kanji_card");
}

export const isRejection = (code: string) => code === "not_study_note" || code === "no_items";

export function probabilityText(value: number | undefined): string | null {
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(2) : null;
}
