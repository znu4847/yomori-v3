// 작업 목록. 에이전트를 한 번 부른 작업 하나가 한 줄이다(시안 10·05). 좁은 화면은 한자 단추 한 줄(09).
import { useEffect, useRef } from "react";
import type { WorkflowTask } from "../../../api/admin";
import { Badge, isOneChar, KanjiBox } from "./parts";
import { count, DASH, duration, finishedCount, TASK_STATUS, tokensLabel } from "./trace";

function minutes(task: WorkflowTask) {
  return task.elapsed_s === null ? `${DASH}분` : duration(task.elapsed_s);
}

// 방식 B와 C의 에이전트는 작업 하나가 카드 한 장, 한자 한 자, 단어 한 묶음이다. 목록이 한 종류뿐이면 머리에 적는다
export const TASK_GROUPS: Record<string, string> = { card_agent: "카드별", kanji_agent: "한자별", word_agent: "묶음별" };

function commonKind(tasks: WorkflowTask[]) {
  const kinds = new Set(tasks.map((task) => task.kind));
  return kinds.size === 1 ? [...kinds][0] : null;
}

export function TaskStats({ task }: { task: WorkflowTask }) {
  return <span className="wf-stats">
    <span>도구 {count(task.calls, "회")}</span>
    <span>{tokensLabel(task.tokens)}</span>
    <span>{minutes(task)}</span>
  </span>;
}

export function TaskList({ tasks, selected, loading, onPick }: {
  tasks: WorkflowTask[];
  selected: number | null;
  loading: boolean;
  onPick: (id: number) => void;
}) {
  const kind = commonKind(tasks);
  const list = useRef<HTMLUListElement>(null);
  // 고른 작업이 목록의 보이는 곳 밖이면 목록만 굴려 보인다(페이지는 굴리지 않는다)
  useEffect(() => {
    const box = list.current;
    const row = box?.querySelector<HTMLElement>(`[data-task="${selected}"]`)?.parentElement;
    if (!box || !row) return;
    if (row.offsetTop < box.scrollTop) box.scrollTop = row.offsetTop;
    else if (row.offsetTop + row.offsetHeight > box.scrollTop + box.clientHeight) {
      box.scrollTop = row.offsetTop + row.offsetHeight - box.clientHeight;
    }
  }, [selected, tasks.length]);
  return <section className="wf-panel wf-tasks" aria-label="작업 목록">
    <header className="wf-tasks-head">
      <h3>작업 목록 <span className="wf-count">{finishedCount(tasks)}/{tasks.length}</span></h3>
      {kind !== null && TASK_GROUPS[kind] && <span className="wf-tasks-group">{TASK_GROUPS[kind]}</span>}
    </header>
    <ul className="wf-task-list" ref={list}>
      {loading && <li className="wf-empty">불러오는 중</li>}
      {!loading && tasks.length === 0 && <li className="wf-empty">아직 작업이 없습니다.</li>}
      {tasks.map((task) => {
        const active = task.id === selected;
        const status = TASK_STATUS[task.status];
        return <li key={task.id}>
          <button type="button" className={`wf-task${active ? " is-selected" : ""}`} aria-pressed={active}
            data-task={task.id} onClick={() => onPick(task.id)}>
            <KanjiBox char={task.target} selected={active} />
            <span className="wf-task-main">
              <span className="wf-task-kind">{task.kind}</span>
              <TaskStats task={task} />
            </span>
            <Badge tone={status.tone}>{status.text}</Badge>
          </button>
        </li>;
      })}
    </ul>
  </section>;
}

export function TaskStrip({ tasks, selected, onPick }: {
  tasks: WorkflowTask[];
  selected: number | null;
  onPick: (id: number) => void;
}) {
  const kind = commonKind(tasks);
  const current = tasks.find((task) => task.id === selected);
  return <section className="wf-strip" aria-label="작업 목록">
    <header className="wf-strip-head">
      <h3>작업 목록 <span>{finishedCount(tasks)}/{tasks.length}</span></h3>
      {kind && <span className="wf-strip-kind">{kind}</span>}
    </header>
    <div className="wf-strip-cards">
      {tasks.map((task) => {
        const active = task.id === selected;
        return <button key={task.id} type="button" lang="ja" aria-pressed={active} data-task={task.id}
          aria-label={`${task.target ?? "–"} ${TASK_STATUS[task.status].text}`}
          className={`wf-strip-card wf-strip-${task.status}${isOneChar(task.target) ? "" : " is-text"}${active ? " is-selected" : ""}`}
          onClick={() => onPick(task.id)}>{task.target ?? "–"}</button>;
      })}
    </div>
    {current && <p className="wf-strip-now">
      <span className={`wf-strip-name wf-tone-${TASK_STATUS[current.status].tone}`}>
        <span lang="ja">{current.target ?? "–"}</span> {TASK_STATUS[current.status].text}
      </span>
      <TaskStats task={current} />
    </p>}
  </section>;
}
