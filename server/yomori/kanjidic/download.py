import re

from yomori.jmdict.download import download

# 읽기(음, 훈, 한국어 음)는 언어판과 상관없이 모두 들어 있다. 가장 작은 영어판을 받는다.
ASSET_NAME = re.compile(r"kanjidic2-en-[0-9][A-Za-z0-9._+-]*\.json\.zip")

if __name__ == "__main__":
    print(download(ASSET_NAME))
