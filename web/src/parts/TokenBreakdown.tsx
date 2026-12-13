// 토큰의 종류와 정가 기준 가격을 한 줄씩 보인다. 워크플로 머리의 펼침과 맨 위 띠(UsageBar)의 펼침이 같이 쓴다.
import type { TokenUsage } from "../api/usage";
import { costText } from "../api/usage";
import { tokenText } from "../screens/admin/importList";
import "../styles/token-breakdown.css";

export function priceNote(usage: TokenUsage): string | null {
  const notes = [];
  // 단가표(YOMORI_PRICES)가 없으면 unpriced_tokens도 null이다
  if (usage.unpriced_tokens === null) notes.push("단가표가 없어 가격을 매기지 않았습니다");
  if (usage.estimated) notes.push(`종류는 아는 기록만 나눴고(합계 ${tokenText(usage.tokens)}), 모르는 기록의 가격은 모두 입력으로 쳐서 어림했습니다`);
  if (usage.unpriced_tokens) notes.push(`단가표에 없는 모델의 ${tokenText(usage.unpriced_tokens)} 토큰은 가격에서 빠졌습니다`);
  return notes.length ? notes.join(". ") : null;
}

export function TokenBreakdown({ usage }: { usage: TokenUsage }) {
  const rows: [string, string][] = [
    ["입력", tokenText(usage.input)],
    ["캐시 읽기", tokenText(usage.cache_read)],
    ["캐시 쓰기", tokenText(usage.cache_write)],
    ["출력", tokenText(usage.output)],
    ["그중 추론", tokenText(usage.reasoning)],
    ["정가", costText(usage.cost_usd)],
  ];
  const note = priceNote(usage);
  return <div className="token-breakdown">
    <dl>
      {rows.map(([label, value]) => <div key={label} className="token-breakdown-row">
        <dt>{label}</dt><dd>{value}</dd>
      </div>)}
    </dl>
    {note && <p className="token-breakdown-note">{note}.</p>}
  </div>;
}
