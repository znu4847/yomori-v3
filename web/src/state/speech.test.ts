import { afterEach, describe, expect, it, vi } from "vitest";
import { japaneseVoice, speak, unlockSpeech } from "./speech";

class Utterance {
  text: string;
  lang = "";
  voice: unknown = null;
  rate = 1;
  volume = 1;
  constructor(text: string) { this.text = text; }
}

function fakeSpeech(voices: { lang: string; localService: boolean; name: string }[]) {
  const spoken: Utterance[] = [];
  const speech = {
    getVoices: () => voices,
    speak: (utterance: Utterance) => { spoken.push(utterance); },
    cancel: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  };
  vi.stubGlobal("window", { speechSynthesis: speech });
  vi.stubGlobal("SpeechSynthesisUtterance", Utterance);
  return { spoken, speech };
}

afterEach(() => { vi.unstubAllGlobals(); });

describe("듣기의 소리", () => {
  it("음성 합성이 없으면 말하지 않는다", () => {
    expect(japaneseVoice()).toBeNull();
    expect(speak("こうしょう")).toBe(false);
  });

  it("일본어 목소리가 없으면 말하지 않는다. 소리를 푸는 것은 목록이 오기 전에도 한다", () => {
    const { spoken } = fakeSpeech([{ lang: "en-US", localService: true, name: "en" }]);
    expect(speak("こうしょう")).toBe(false);
    expect(spoken).toEqual([]);
    unlockSpeech();
    expect(spoken).toMatchObject([{ text: " ", volume: 0 }]);
  });

  it("이 기기의 ja-JP 목소리로 읽기를 말한다. 말하던 것은 끊는다", () => {
    const remote = { lang: "ja-JP", localService: false, name: "remote" };
    const local = { lang: "ja_JP", localService: true, name: "local" };
    const { spoken, speech } = fakeSpeech([{ lang: "ko-KR", localService: true, name: "ko" }, remote, local]);
    expect(japaneseVoice()).toBe(local);
    expect(speak("こうしょう")).toBe(true);
    expect(speech.cancel).toHaveBeenCalledOnce();
    expect(spoken).toMatchObject([{ text: "こうしょう", lang: "ja-JP", voice: local }]);
    // 사파리를 위해 누른 그 안에서 소리 없는 말을 한 번 한다.
    unlockSpeech();
    expect(spoken[1]).toMatchObject({ text: " ", volume: 0 });
  });
});
