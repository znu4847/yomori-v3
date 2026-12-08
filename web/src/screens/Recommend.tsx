// 추천받기의 창. specs/screens/recommend.md를 따른다.
// 메뉴의 "추천", 단어 상세와 카테고리 상세의 머리에서 연다. 늘 떠 있는 RecommendHost가 그린다.
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { ApiError, fetchApi } from "../api/fetch";
import type { SearchResult } from "../api/types";
import type { MenuAction } from "../registry";
import { intakeKey, pausedLabel } from "../state/intake";
import {
  MAX_SEEDS, MISS_LIMIT, POLL_MS, closeRecommend, headline, needsPolling, openRecommend, recommendationsKey,
  registeredLabel, sameSeed, seedText, setSeeds, showReading, useRecommendState,
} from "../state/recommend";
import type { Recommendations, RecommendedItem, Seed } from "../state/recommend";
import "../styles/recommend.css";

const KIND_NAME = { word: "단어", category: "카테고리" } as const;
// 씨앗을 찾을 때 보이는 수
const FOUND_WORDS = 8;
const FOUND_CATEGORIES = 5;
const SEARCH_DELAY = 250;

let searchInput: HTMLInputElement | null = null;

// 누른 그 자리에서 창을 그린다. 씨앗이 없으면 찾기 칸에 커서를 둔다(아이패드의 자판이 올라온다).
function show(seed?: Seed) {
  flushSync(() => openRecommend(seed));
  searchInput?.focus();
}

// 메뉴의 "추천"
export const openRecommendWindow: MenuAction = () => show();

// 단어 상세와 카테고리 상세의 머리에 두는 단추
export function RecommendButton({ seed }: { seed: Seed }) {
  return <button type="button" className="recommend-open" onClick={() => show(seed)}>추천받기</button>;
}

export function RecommendHost() {
  const { open, seeds } = useRecommendState();
  return open ? <RecommendDialog seeds={seeds} /> : null;
}

function SeedPicker({ seeds, close }: { seeds: Seed[]; close: () => void }) {
  const [text, setText] = useState("");
  const [needle, setNeedle] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setNeedle(text.trim()), SEARCH_DELAY);
    return () => clearTimeout(timer);
  }, [text]);
  const query = useQuery({
    queryKey: ["search", needle],
    queryFn: ({ signal }) => fetchApi<SearchResult>("/search?q=" + encodeURIComponent(needle), { signal }),
    enabled: needle !== "",
    placeholderData: keepPreviousData,
  });
  const words = (query.data?.words ?? []).flatMap((cell) => cell.readings.map(({ id, reading }) => ({
    seed: { kind: "word" as const, id, label: cell.surface }, reading, glosses: cell.glosses,
  }))).slice(0, FOUND_WORDS);
  const categories = (query.data?.categories ?? []).slice(0, FOUND_CATEGORIES).map(({ id, name, word_count }) => ({
    seed: { kind: "category" as const, id, label: name }, count: word_count,
  }));
  const pick = (seed: Seed) => {
    if (!seeds.some((chosen) => sameSeed(chosen, seed))) setSeeds([...seeds, seed]);
    setText("");
    setNeedle("");
    close();
  };
  return <div className="seed-picker">
    <input className="seed-search" type="search" placeholder="단어나 카테고리 찾기" aria-label="단어나 카테고리 찾기"
      ref={(element) => { searchInput = element; }} autoFocus
      autoComplete="off" autoCapitalize="off" autoCorrect="off" spellCheck={false}
      value={text} onChange={(event) => setText(event.target.value)} />
    {needle === "" ? <p className="muted">단어는 표기, 읽기, 뜻으로, 카테고리는 이름으로 찾는다</p>
      : query.isError ? <p className="rec-error">찾지 못했다. 다시 적어 주세요</p>
      : query.data && (words.length || categories.length
        ? <ul className="seed-options">
          {categories.map(({ seed, count }) => <li key={"c" + seed.id}>
            <button type="button" className="seed-option" onClick={() => pick(seed)}>
              <span className="seed-kind">카테고리</span><span>{seed.label}</span>
              <span className="seed-option-note">단어 {count}</span>
            </button>
          </li>)}
          {words.map(({ seed, reading, glosses }) => <li key={"w" + seed.id}>
            <button type="button" className="seed-option" onClick={() => pick(seed)}>
              <span className="seed-kind">단어</span><span lang="ja">{seed.label}</span>
              {reading !== seed.label && <span className="seed-option-note" lang="ja">{reading}</span>}
              <span className="seed-option-note">{glosses.join(", ")}</span>
            </button>
          </li>)}
        </ul>
        : <p className="muted">맞는 단어나 카테고리가 없다</p>)}
  </div>;
}

function ItemRow({ item, pending, failed, register }: {
  item: RecommendedItem;
  pending: boolean;
  failed: boolean;
  register: () => void;
}) {
  return <li className="rec-row">
    <div className="rec-word" lang="ja">
      {showReading(item) && <span className="rec-reading">{item.reading}</span>}
      <span className="rec-surface">{item.surface}</span>
    </div>
    <div className="rec-text">
      <p className="rec-gloss">{item.glosses.join(", ")}</p>
      <p className="rec-reason">{item.reason}</p>
      {failed && <p className="rec-error">등록하지 못했다. 다시 눌러 주세요</p>}
    </div>
    <div className="rec-action">
      {item.state === "new" && <button type="button" className="rec-register" disabled={pending} onClick={register}>
        등록
      </button>}
      {item.state === "registered" && <span className={"rec-done" + (item.intake?.status === "불가" ? " stopped" : "")}>
        {registeredLabel(item)}
      </span>}
      {item.state === "exists" && <span className="rec-exists">이미 있다</span>}
    </div>
  </li>;
}

function RecommendDialog({ seeds }: { seeds: Seed[] }) {
  const client = useQueryClient();
  const [picking, setPicking] = useState(seeds.length === 0);
  const [asking, setAsking] = useState(false);
  const [askFailed, setAskFailed] = useState(false);
  const [registering, setRegistering] = useState<Record<number, boolean>>({});
  const [registerFailed, setRegisterFailed] = useState<Record<number, boolean>>({});
  const key = recommendationsKey(seeds);
  const query = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => fetchApi<Recommendations>("/recommendations?seeds=" + seedText(seeds), { signal }),
    enabled: seeds.length > 0,
    // 서버에 닿지 않거나 서버가 오류를 내면 다시 받는다. 씨앗이 지워졌거나(404) 형식이 틀린 것(400)은 다시 받아도 같다.
    retry: (_count, error) => !(error instanceof ApiError && error.status >= 400 && error.status < 500),
    retryDelay: POLL_MS,
    refetchInterval: (current) => needsPolling(current.state.data) ? POLL_MS : false,
  });
  // 씨앗을 바꾸면 보내지 못했다는 알림은 지난 씨앗의 것이다.
  const seedsKey = seedText(seeds);
  const lastSeeds = useRef(seedsKey);
  if (lastSeeds.current !== seedsKey) {
    lastSeeds.current = seedsKey;
    if (askFailed) setAskFailed(false);
  }

  const data = query.data;
  const rounds = data?.rounds ?? [];
  const items = rounds.flatMap((round) => round.items);
  const latest = rounds.at(-1);
  const waiting = latest?.status === "waiting";
  const tokens = rounds.reduce((sum, round) => sum + round.tokens, 0);
  const full = seeds.length >= MAX_SEEDS;

  async function ask() {
    if (!seeds.length || asking) return;
    setAsking(true);
    setAskFailed(false);
    // 받던 것이 늦게 와서 새로 올린 것을 덮지 않게 한다.
    await client.cancelQueries({ queryKey: recommendationsKey(seeds) });
    try {
      const next = await fetchApi<Recommendations>("/recommendations", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ seeds: seeds.map(({ kind, id }) => ({ kind, id })) }),
      });
      client.setQueryData(recommendationsKey(seeds), next);
    } catch {
      setAskFailed(true);
    } finally {
      setAsking(false);
    }
  }

  async function register(item: RecommendedItem) {
    setRegistering((rows) => ({ ...rows, [item.id]: true }));
    setRegisterFailed((rows) => ({ ...rows, [item.id]: false }));
    try {
      await fetchApi<unknown>(`/recommendations/items/${item.id}/register`, { method: "POST" });
      // 등록한 단어는 단어 추가의 진행 자리와 왼쪽 아래의 진행 표시에도 나온다.
      void client.invalidateQueries({ queryKey: intakeKey });
      void client.invalidateQueries({ queryKey: ["words"] });
    } catch {
      setRegisterFailed((rows) => ({ ...rows, [item.id]: true }));
    } finally {
      // 다른 기기에서 이미 등록했을 수 있다. 성공해도 실패해도 지금의 상태를 다시 받는다.
      await client.invalidateQueries({ queryKey: key });
      setRegistering((rows) => ({ ...rows, [item.id]: false }));
    }
  }

  const removeSeed = (seed: Seed) => setSeeds(seeds.filter((chosen) => !sameSeed(chosen, seed)));
  const waitingLine = <p className="rec-waiting" role="status">
    {data?.paused_until ? pausedLabel(data.paused_until) : "추천을 받는 중"}
    {!data?.paused_until && <span className="rec-pulse" aria-hidden="true" />}
  </p>;

  return <div className="overlay recommend-overlay">
    <button type="button" className="scrim" aria-label="추천받기 닫기" onClick={closeRecommend} />
    <section className="recommend" role="dialog" aria-modal="true" aria-labelledby="recommend-title">
      <div className="recommend-top">
        <header className="recommend-head">
          <h2 id="recommend-title">추천받기</h2>
          <button type="button" className="text-button recommend-close" onClick={closeRecommend}>닫기</button>
        </header>
        <div className="seed-row">
          <span className="seed-label">무엇으로</span>
          {seeds.map((seed) => <span key={seed.kind + seed.id} className="seed-chip">
            <span className="seed-kind">{KIND_NAME[seed.kind]}</span>
            <span lang={seed.kind === "word" ? "ja" : undefined}>{seed.label}</span>
            <button type="button" aria-label={seed.label + " 빼기"} onClick={() => removeSeed(seed)}>×</button>
          </span>)}
          {!full && <button type="button" className={"seed-add" + (picking ? " open" : "")} aria-expanded={picking}
            onClick={() => setPicking(!picking)}>＋ 단어나 카테고리</button>}
          {full && <span className="seed-hint">다섯까지 고를 수 있다</span>}
        </div>
        {picking && !full && <SeedPicker seeds={seeds} close={() => setPicking(false)} />}
      </div>

      <div className="recommend-body">
        {seeds.length === 0
          ? <p className="rec-empty">단어와 카테고리를 다섯까지 섞어 고른다. 고른 것과 이어지는 새 단어를 에이전트가 추천한다</p>
          // 받지 못하면 3초마다 다시 받는다(retry). 그동안 오류로 굳지 않으므로 못 받은 횟수로 본다.
          : !data && query.failureCount > 0
            ? <p className="rec-error">{query.error instanceof ApiError && query.error.status === 404
              ? `고른 것 가운데 지워진 것이 있다(${query.error.message}). 빼고 다시 고른다`
              : "추천의 기록을 받지 못했다. 다시 받는 중"}</p>
            : data && <>
              {/* 받은 것이 없을 때만 위에 둔다. 받은 뒤에는 목록의 아래에 "다른 추천 더 받기"가 있다. */}
              {!items.length && !waiting && <button type="button" className="rec-ask" disabled={asking}
                onClick={() => void ask()}>추천받기</button>}
              {!items.length && waiting && waitingLine}
              {latest?.status === "failed" && <p className="rec-error">
                추천을 받지 못했다. 다시 눌러 주세요{latest.reason && <span className="rec-error-reason">{latest.reason}</span>}
              </p>}
              {askFailed && <p className="rec-error">보내지 못했다. 다시 눌러 주세요</p>}
              {items.length > 0 && <>
                <h3 className="rec-headline">{headline(items)}</h3>
                <ul className="rec-list">
                  {items.map((item) => <ItemRow key={item.id} item={item} pending={!!registering[item.id]}
                    failed={!!registerFailed[item.id]} register={() => void register(item)} />)}
                </ul>
                {latest?.status === "done" && latest.items.length === 0 && rounds.length > 1 &&
                  <p className="rec-note">새로 보일 추천이 없었다</p>}
                {waiting ? waitingLine : <button type="button" className="rec-more" disabled={asking}
                  onClick={() => void ask()}>다른 추천 더 받기</button>}
              </>}
              {!items.length && latest?.status === "done" && <p className="rec-note">새로 보일 추천이 없었다</p>}
              {items.length > 0 && <p className="rec-foot">
                에이전트가 골랐다 · {tokens.toLocaleString()} 토큰 · 뜻과 읽기는 등록하면 사전과 에이전트가 다시 쓴다
              </p>}
              {query.failureCount >= MISS_LIMIT && <p className="rec-error">상태를 받지 못하고 있다</p>}
            </>}
      </div>
    </section>
  </div>;
}
