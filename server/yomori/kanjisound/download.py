from yomori.config import get_settings
from yomori.kanjirel.download import _save

# 받아 두는 이름과 주소. 이름은 `load.py`가 찾는 이름과 같다.
SOURCE_URL = "https://raw.githubusercontent.com/mifunetoshiro/kanjium/master/data/source_files/kanjidict.txt"
SOURCE_NAME = "kanjium-kanjidict.txt"


def download():
    directory = get_settings().dictionary_source_dir
    directory.mkdir(parents=True, exist_ok=True)
    return _save(SOURCE_URL, directory / SOURCE_NAME)


if __name__ == "__main__":
    print(download())
