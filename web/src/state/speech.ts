import { useEffect, useState } from "react";

// 듣기의 소리. 브라우저의 음성 합성(Web Speech API)으로 낸다. 서버의 음성은 쓰지 않는다.
// "checking"은 목소리 목록이 아직 오지 않은 때다. 크롬은 목록을 늦게 주고, 그동안은 듣기를 막지 않는다.
export type VoiceState = "checking" | "ready" | "none";

// 목록이 이만큼 기다려도 오지 않으면 일본어 목소리가 없다고 본다.
export const VOICE_WAIT = 2000;

function synthesis(): SpeechSynthesis | null {
  return typeof window !== "undefined" && "speechSynthesis" in window && typeof SpeechSynthesisUtterance !== "undefined"
    ? window.speechSynthesis : null;
}

// ja-JP(안드로이드는 ja_JP)의 목소리. 이 기기에 있는 것을 먼저 쓴다.
export function japaneseVoice(): SpeechSynthesisVoice | null {
  const voices = synthesis()?.getVoices() ?? [];
  const japanese = voices.filter((voice) => /^ja([-_]|$)/i.test(voice.lang));
  return japanese.find((voice) => voice.localService) ?? japanese[0] ?? null;
}

export function useJapaneseVoice(): VoiceState {
  const [state, setState] = useState<VoiceState>(() =>
    !synthesis() ? "none" : japaneseVoice() ? "ready" : "checking");
  useEffect(() => {
    const speech = synthesis();
    if (!speech) return;
    const check = () => {
      if (japaneseVoice()) setState("ready");
    };
    check();
    // 목록은 나중에 바뀔 수 있다. 늦게 온 일본어 목소리도 받는다.
    speech.addEventListener("voiceschanged", check);
    // 목록을 채우고도 voiceschanged를 내지 않는 브라우저가 있어 끝에 한 번 더 본다.
    const timer = setTimeout(() => setState((now) => now !== "checking" ? now : japaneseVoice() ? "ready" : "none"), VOICE_WAIT);
    return () => {
      speech.removeEventListener("voiceschanged", check);
      clearTimeout(timer);
    };
  }, []);
  return state;
}

// 읽기를 말한다. 말하던 것은 끊는다. 일본어 목소리가 없으면 아무것도 하지 않고 false다.
export function speak(text: string): boolean {
  const speech = synthesis();
  const voice = japaneseVoice();
  if (!speech || !voice) return false;
  speech.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.voice = voice;
  utterance.lang = "ja-JP";
  utterance.rate = 0.9;
  speech.speak(utterance);
  return true;
}

// 아이패드와 아이폰의 사파리는 사용자가 누른 그 안에서 한 번 말해야 그 뒤에 소리를 낸다.
// 문제를 받으러 가는 단추(시작, 이어서 풀기, 다시 풀기)를 누를 때 소리 없는 말을 한 번 한다.
// 문제는 받은 뒤에 보이므로 첫 문제의 소리는 누른 그 안이 아니다.
// 목소리 목록이 아직 오지 않았어도 한다. 빈 글은 iOS가 건너뛴다는 보고가 있어 빈칸 하나를 말한다.
export function unlockSpeech() {
  const speech = synthesis();
  if (!speech) return;
  const utterance = new SpeechSynthesisUtterance(" ");
  utterance.volume = 0;
  speech.speak(utterance);
}

export function stopSpeech() {
  synthesis()?.cancel();
}
