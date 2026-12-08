import type { MapCenter } from "../api/map";
import { openMap } from "../state/map";
import { closePeek } from "../state/peek";

// 상세의 머리에 붙는 "지도". 그 항목을 가운데로 관계 지도를 연다.
export function MapButton({ center }: { center: MapCenter }) {
  return <button type="button" className="map-button" onClick={() => {
    closePeek();
    openMap(center);
  }}>
    <svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="2.6" /><circle cx="3.6" cy="4.4" r="1.8" />
      <circle cx="16.4" cy="5" r="1.8" /><circle cx="15" cy="16" r="1.8" /><path d="M8 8.4 5 5.6M12.2 8.8l2.7-2.6M11.6 12l2.3 2.6" /></svg>
    지도
  </button>;
}
