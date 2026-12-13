// 맨 위 띠: 오늘(지난 09:00부터) 쓴 토큰 / 하루 몫, 정가 기준 가격(무료 몫 모델분이면 "무료 몫"), 다시 채워지는 때.
// 명세 "v3 개요"의 공개 실습. 어디에 붙일지는 관문이 정하고, 지금은 관리 화면 머리 밑에 붙인다.
// "자세히"를 누르면 토큰의 종류와 모델마다의 양을 펼친다(마우스를 올려야만 보이는 것은 없다).
import { useId, useState } from "react";
import type { UsageToday } from "../api/usage";
import { costText, useTokenLimit, useUsageToday } from "../api/usage";
import { tokenText } from "../screens/admin/importList";
import { TokenBreakdown } from "./TokenBreakdown";
import "../styles/token-breakdown.css";

// 가격의 글. 모두 무료 몫 모델이면 "무료 몫"과 그 정가, 섞였으면 둘을 나눠 적는다
export function priceText(usage: UsageToday): string {
  if (!usage.prices) return "가격 – (단가표 없음)";
  const free = usage.free_share, paid = usage.paid;
  if (usage.tokens === 0) return "정가 $0";
  if (paid.tokens === 0) return `무료 몫 · 정가 ${costText(free.cost_usd)}`;
  if (free.tokens === 0) return `정가 ${costText(paid.cost_usd)}`;
  return `무료 몫 정가 ${costText(free.cost_usd)} · 그 밖 ${costText(paid.cost_usd)}`;
}

export function resetText(at: string): string {
  const time = new Date(at);
  if (Number.isNaN(time.getTime())) return "–";
  return `${String(time.getHours()).padStart(2, "0")}:${String(time.getMinutes()).padStart(2, "0")}`;
}

export function UsageBar() {
  const usage = useUsageToday();
  const limit = useTokenLimit().data ?? null;
  const [open, setOpen] = useState(false);
  const panel = useId();
  const data = usage.data;
  if (!data) {
    return <section className="usage-bar" aria-label="오늘 쓴 토큰">
      <p className="usage-bar-line">{usage.isError ? "오늘 쓴 토큰을 불러오지 못했습니다" : "오늘 쓴 토큰을 불러오는 중"}</p>
    </section>;
  }
  return <section className="usage-bar" aria-label="오늘 쓴 토큰">
    <div className="usage-bar-line">
      <span className="usage-bar-tokens">
        오늘 <strong>{tokenText(data.tokens)}</strong> / {tokenText(limit)} 토큰{data.estimated ? " (일부 어림)" : ""}
      </span>
      <span className="usage-bar-price">{priceText(data)}</span>
      <span className="usage-bar-reset">{resetText(data.resets_at)}에 다시 채워짐</span>
      <button type="button" className="usage-bar-toggle" aria-expanded={open} aria-controls={panel}
        onClick={() => setOpen(!open)}>{open ? "접기" : "자세히"}</button>
    </div>
    {open && <div id={panel} className="usage-bar-panel">
      <TokenBreakdown usage={data} />
      {data.models.length > 0 && <ul className="usage-bar-models" aria-label="모델마다">
        {data.models.map((row) => <li key={row.model ?? ""}>
          <span className="usage-bar-model">{row.model ?? "모델 모름"}</span>
          <span>{row.free_share === true ? "무료 몫" : row.free_share === false ? "유료" : "단가 없음"}</span>
          <span>{tokenText(row.tokens)} 토큰</span>
          <span>{row.cost_usd === null ? "–" : costText(row.cost_usd)}</span>
        </li>)}
      </ul>}
    </div>}
  </section>;
}
