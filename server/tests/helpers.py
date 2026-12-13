"""테스트가 함께 쓰는 값."""
from importlib.util import find_spec

# TestClient의 이벤트 루프. uvloop이 있으면 쓴다.
BACKEND_OPTIONS = {"use_uvloop": find_spec("uvloop") is not None}
