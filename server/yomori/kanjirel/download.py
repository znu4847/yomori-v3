import json
import re
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen

from yomori.config import get_settings

KANJIVG_RELEASE_URL = "https://api.github.com/repos/KanjiVG/kanjivg/releases/latest"
KANJIVG_ASSET = re.compile(r"kanjivg-[0-9]+\.xml\.gz")
YENCKEN_URL = "https://lars.yencken.org/datasets/kanji-confusion/"
# 받아 두는 이름과 주소. 이름은 `load.py`의 `SIMILAR_SOURCES`와 같다.
FILES = {
    "kanjium-lookalikes.txt":
        "https://raw.githubusercontent.com/mifunetoshiro/kanjium/master/data/source_files/lookalikes.txt",
    "yencken-flashcards.csv": YENCKEN_URL + "flashcards.csv",
    "yencken-stroke.csv": YENCKEN_URL + "jyouyou__strokeEditDistance.csv",
    "yencken-radical.csv": YENCKEN_URL + "jyouyou__yehAndLiRadical.csv",
}
USER_AGENT = "kanji-data-download"


def _open(url: str):
    return urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=60)


def _save(url: str, destination: Path) -> Path:
    with NamedTemporaryFile(dir=destination.parent, delete=False) as output:
        temporary_path = Path(output.name)
        try:
            with _open(url) as response:
                shutil.copyfileobj(response, output)
            output.close()
            temporary_path.replace(destination)
        finally:
            temporary_path.unlink(missing_ok=True)
    return destination


def download() -> list[Path]:
    with _open(KANJIVG_RELEASE_URL) as response:
        release = json.load(response)
    asset = next((item for item in release["assets"] if KANJIVG_ASSET.fullmatch(item["name"])), None)
    if asset is None:
        raise ValueError(f"KanjiVG의 최신 릴리스에 {KANJIVG_ASSET.pattern}에 맞는 파일이 없습니다.")

    directory = get_settings().dictionary_source_dir
    directory.mkdir(parents=True, exist_ok=True)
    saved = [_save(asset["browser_download_url"], directory / asset["name"])]
    saved += [_save(url, directory / name) for name, url in FILES.items()]
    return saved


if __name__ == "__main__":
    for path in download():
        print(path)
