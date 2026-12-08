import json
import re
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryFile
from urllib.request import Request, urlopen
from zipfile import ZipFile

from yomori.config import get_settings

LATEST_RELEASE_URL = "https://api.github.com/repos/scriptin/jmdict-simplified/releases/latest"
ASSET_NAME = re.compile(r"jmdict-eng-[0-9][A-Za-z0-9._+-]*\.json\.zip")
USER_AGENT = "yomori-jmdict-download"


def _request(url: str) -> Request:
    return Request(url, headers={"User-Agent": USER_AGENT})


def download(asset_name: re.Pattern[str] = ASSET_NAME) -> Path:
    with urlopen(_request(LATEST_RELEASE_URL), timeout=60) as response:
        release = json.load(response)
    asset = next((item for item in release["assets"] if asset_name.fullmatch(item["name"])), None)
    if asset is None:
        raise ValueError(f"최신 릴리스에 {asset_name.pattern}에 맞는 JSON 압축 파일이 없습니다.")

    directory = get_settings().dictionary_source_dir
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / asset["name"].removesuffix(".zip")

    with TemporaryFile(dir=directory) as archive:
        with urlopen(_request(asset["browser_download_url"]), timeout=60) as response:
            shutil.copyfileobj(response, archive)
        with ZipFile(archive) as zipped:
            members = [
                item for item in zipped.infolist()
                if not item.is_dir() and item.filename.endswith(".json")
            ]
            if len(members) != 1:
                raise ValueError("사전 압축 파일에 JSON 항목이 하나 있어야 합니다.")
            with NamedTemporaryFile(dir=directory, delete=False) as output:
                temporary_path = Path(output.name)
                try:
                    with zipped.open(members[0]) as source:
                        shutil.copyfileobj(source, output)
                    output.close()
                    temporary_path.replace(destination)
                finally:
                    temporary_path.unlink(missing_ok=True)

    return destination


if __name__ == "__main__":
    print(download())
