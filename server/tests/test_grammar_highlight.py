"""예문에서 문형의 고정 부분을 찾아 표시한다 (42). 문형은 노트의 실제 것이다."""
from yomori.importer.grammar_highlight import find_marks, highlights


def marked(pattern, sentence, kanji=()):
    return [sentence[start:end] for start, end in find_marks(pattern, list(kanji), sentence)]


def form(text, spelling):
    return {"text": text, "spelling": spelling}


def test_a_single_fixed_part():
    assert marked("〜が早いか", "ベルが鳴るが早いか、学生たちは一斉に教室を飛び出した。") == ["が早いか"]
    assert marked("〜といえども", "経験豊富な専門家といえども、判断を誤ることはある。") == ["といえども"]
    assert marked("〜べく", "試験に合格するべく、毎日図書館に通っている。") == ["べく"]


def test_every_fixed_part_in_order():
    assert marked("ひとり〜のみならず", "ひとり都市部のみならず、地方でも人口減少が深刻化している。") == ["ひとり", "のみならず"]
    assert marked("ただ〜のみ", "ただ祈るのみだ。") == ["ただ", "のみ"]
    assert marked("〜つ〜つ", "行きつ戻りつしながら考えた。") == ["つ", "つ"]
    assert marked("〜（よ）うが〜まいが", "雨が降ろうが降るまいが、試合は行う。") == ["うが", "まいが"]
    assert marked("〜（よ）うが〜まいが", "食べようが食べまいが、君の自由だ。") == ["ようが", "まいが"]


def test_parentheses_are_optional_and_kept_when_present():
    assert marked("〜て（こそ）はじめて", "失敗を重ねてこそはじめて、計画の問題点が見えてくる。") == ["てこそはじめて"]
    assert marked("〜て（こそ）はじめて", "親になってはじめて、親の苦労が分かった。") == ["てはじめて"]
    # 앞의 て가 で이면 그것을 빼고 찾는다
    assert marked("〜て（こそ）はじめて", "本を読んではじめて、その意味が分かった。") == ["はじめて"]
    assert marked("〜に（は）及ばない", "わざわざ来るには及ばない。") == ["には及ばない"]
    assert marked("〜に（は）及ばない", "心配するに及ばない。") == ["に及ばない"]
    assert marked("〜まで（のこと）だ", "事実を言ったまでのことだ。") == ["までのことだ"]
    assert marked("〜まで（のこと）だ", "事実を言ったまでだ。") == ["までだ"]
    # 괄호 뒤가 활용했으면 그 앞까지를 표시한다
    assert marked("〜まで（のこと）だ", "事実を言ったまでのことです。") == ["までのこと"]
    assert marked("〜と〜（と）があいまって", "才能と努力とがあいまって、成功した。") == ["と", "とがあいまって"]


def test_kanji_spellings():
    assert marked("〜かたわら", "仕事の傍ら、小説を書く。", [form("かたわら", "傍ら")]) == ["傍ら"]
    assert marked("〜て（こそ）はじめて", "実際に現場を歩いてこそ初めて、住民の不安を理解できる。",
                  [form("はじめて", "初めて")]) == ["てこそ初めて"]
    assert marked("ひとり〜のみならず", "一人研究者のみならず、企業も注目している。", [form("ひとり", "一人")]) == ["一人", "のみならず"]
    assert marked("〜にかこつけて", "仕事に託けて、旅行を楽しんだ。", [form("かこつけて", "託けて")]) == ["に託けて"]
    assert marked("〜にかこつけて", "視察にかこつけて、幹部は名所を観光して回った。", [form("かこつけて", "託けて")]) == ["にかこつけて"]
    assert marked("〜てしかるべきだ", "彼の努力は評価されて然るべきだ。", [form("しかる", "然る")]) == ["て然るべきだ"]


def test_conjugated_endings():
    # 끝의 활용하는 가나를 떼어도 받는다(40의 검사와 같다)
    assert marked("〜てしかるべきだ", "この点は見直されてしかるべきである。") == ["てしかるべき"]
    assert marked("〜てしかるべきだ", "当然、処分されてしかるべきだ。") == ["てしかるべきだ"]
    assert marked("〜ごとく", "前述のごとく、計画は変更された。") == ["ごとく"]
    assert marked("〜ごとく", "前述の如く、計画は変更された。", [form("ごとく", "如く")]) == ["如く"]
    assert marked("〜ごとき", "私ごときにできる仕事ではない。") == ["ごとき"]
    assert marked("〜かねる", "その案には賛成しかねます。") == ["かね"]


def test_forms_take_the_one_found():
    assert marked("〜だけあって・〜だけに", "重要な会議だけに、発言にも慎重さが求められる。") == ["だけに"]
    assert marked("〜だけあって・〜だけに", "長年暮らしただけあって、理解が深い。") == ["だけあって"]
    assert marked("〜きる・〜きれる・〜きれない", "一人では食べきれない。") == ["きれない"]


def test_the_last_one_when_ambiguous():
    assert marked("〜限り", "力の限り走った。できる限り早く。") == ["限り"]
    assert find_marks("〜限り", [], "力の限り走った。できる限り早く。") == [(11, 13)]


def test_nothing_found_is_plain():
    assert marked("〜が早いか", "ベルが鳴るとすぐ、学生たちは飛び出した。") == []
    assert marked("", "文。") == []
    assert marked("〜にかこつけて", "") == []


def test_highlights_are_utf16_offsets():
    # 𠮟는 자바스크립트에서 두 글자다
    sentence = "𠮟られるが早いか、泣き出した。"
    assert find_marks("〜が早いか", [], sentence) == [(4, 8)]
    assert highlights("〜が早いか", [], sentence) == [[5, 9]]
    assert highlights("〜が早いか", [], "ベルが鳴るが早いか。") == [[5, 9]]


def test_a_later_part_inside_an_earlier_one_does_not_hide_it():
    # 뒤의 ない가 없는(정중형) 문장에서 ないことには 안의 ない를 잡아 앞의 덩어리를 가리지 않는다
    assert marked("〜ないことには〜ない", "やってみないことには分かりません。") == ["ないことには"]
    assert marked("〜ないことには〜ない", "やってみないことには分からない。") == ["ないことには", "ない"]


def test_overlapping_occurrences_take_the_last():
    assert find_marks("〜ああ", [], "あああ") == [(1, 3)]


def test_middle_dot_inside_parentheses_is_a_choice():
    assert marked("〜（の・こと）だ", "言ったのだ。") == ["のだ"]
    assert marked("〜（の・こと）だ", "言ったことだ。") == ["ことだ"]


def test_odd_data_does_not_fail():
    assert highlights("〜あ", [], "\ud800あ") == [[1, 2]]
    assert find_marks("〜かたわら", [form("かたわら", "")], "仕事の合間に。") == []
