import { ApiError } from "../api/fetch";
import { useReadOnly } from "../state/readOnly";
import { JapaneseText } from "./JapaneseText";

function messageOf(error: Error) {
  return error instanceof ApiError ? error.message : "불러오지 못했습니다";
}

export function QueryError({ error, retry, missing }: {
  error: Error;
  retry: () => void;
  missing?: string;
}) {
  if (missing && error instanceof ApiError && error.status === 404) {
    return <p className="query-error" role="status">{missing}</p>;
  }
  return <div className="query-error" role="status">
    <span>{messageOf(error)}</span>
    <button type="button" className="text-button" onClick={retry}>다시 시도</button>
  </div>;
}

export function ReviewBanner({ note, pending, error, confirm }: {
  note: string | null;
  pending: boolean;
  error: Error | null;
  confirm: () => void;
}) {
  const readOnly = useReadOnly();
  return <div className="review-area">
    <div className="review-banner">
      <span className="review-dot" aria-hidden="true" />
      <span className="review-note">확인 필요{note && <> · <JapaneseText text={note} /></>}</span>
      {!readOnly && <button type="button" className="review-confirm" disabled={pending} onClick={confirm}>
        <span>맞음</span>
      </button>}
    </div>
    {error && <p className="review-error" role="alert">{messageOf(error)}</p>}
  </div>;
}
