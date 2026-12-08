const japanese = /([\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}ー]+)/u;

export function JapaneseText({ text }: { text: string }) {
  return text.split(japanese).map((part, index) =>
    index % 2 ? <span key={index} lang="ja">{part}</span> : part);
}
