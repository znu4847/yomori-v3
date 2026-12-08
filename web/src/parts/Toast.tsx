import { useEffect, useState } from "react";

// 2.5초 동안 보였다가 스스로 사라진다. 같은 말을 다시 띄우려면 key를 바꿔 준다.
export function Toast({ message }: { message: string }) {
  const [shown, setShown] = useState(true);
  useEffect(() => {
    const timer = setTimeout(() => setShown(false), 2500);
    return () => clearTimeout(timer);
  }, []);
  return shown ? <p className="toast" role="status">{message}</p> : null;
}
