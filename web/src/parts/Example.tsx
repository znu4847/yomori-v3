import type { WordExample } from "../api/types";

// 문장을 그 단어의 자리 앞, 자리, 뒤로 나눈다. 자리를 찾지 못하면 문장을 그대로 둔다.
export function splitSentence(sentence: string, form: string): [string, string, string] {
  const at = form ? sentence.indexOf(form) : -1;
  return at < 0 ? [sentence, "", ""] : [sentence.slice(0, at), form, sentence.slice(at + form.length)];
}

function ExampleItem({ example }: { example: WordExample }) {
  const [before, word, after] = splitSentence(example.sentence, example.form);
  return <div className="example-item">
    <p className="example-sentence" lang="ja">{before}{word && <mark>{word}</mark>}{after}</p>
    {example.reading && <p className="example-reading" lang="ja">{example.reading}</p>}
    {example.korean && <p className="example-korean">{example.korean}</p>}
    {example.unsure && <p className="example-unsure">
      <span className="small-tag">확신하지 못한 예문</span>
      이 단어의 읽기나 뜻이 틀려 보이거나, 문장이 맞는지 자신이 없습니다
    </p>}
  </div>;
}

// 단어 상세의 예문. 문장, 문장 전체의 읽기, 한국어 뜻이다. 예문이 없는 단어에는 이 영역이 없다.
// 표현은 노트에 적은 만큼 여럿이고 읽기가 없다.
export function ExampleSection({ examples }: { examples: WordExample[] }) {
  return <section className="detail-section word-example">
    <h2 className="section-title">예문</h2>
    {examples.map((example, index) => <ExampleItem key={index} example={example} />)}
  </section>;
}
