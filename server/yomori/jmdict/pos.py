POS_NAMES = {
    "n": "명사",
    "pn": "대명사",
    "num": "수사",
    "ctr": "조수사",
    **dict.fromkeys(("vs", "vs-s", "vs-i", "vs-c"), "する동사"),
    "vt": "타동사",
    "vi": "자동사",
    **dict.fromkeys(("vk", "vz", "vr", "vn", "v-unspec"), "동사"),
    **dict.fromkeys(("adj-i", "adj-ix", "adj-ku", "adj-shiku"), "い형용사"),
    **dict.fromkeys(("adj-na", "adj-nari"), "な형용사"),
    "adj-no": "の형용사",
    "adj-t": "たる형용사",
    "adj-pn": "연체사",
    "adj-f": "연체 수식어",
    "adv": "부사",
    "adv-to": "と부사",
    "aux": "조동사",
    "aux-v": "보조동사",
    "aux-adj": "보조형용사",
    "conj": "접속사",
    "cop": "계사",
    "int": "감탄사",
    "prt": "조사",
    **dict.fromkeys(("pref", "n-pref"), "접두사"),
    **dict.fromkeys(("suf", "n-suf"), "접미사"),
    "exp": "표현",
}


def pos_names(tags: list[str]) -> list[str]:
    names = {}
    for tag in tags:
        name = "동사" if tag.startswith(("v1", "v2", "v4", "v5")) else POS_NAMES.get(tag)
        if name is not None:
            names[name] = None
    return list(names)
