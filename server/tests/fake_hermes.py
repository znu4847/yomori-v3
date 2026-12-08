"""시험에서 hermes 대신 부르는 가짜. `hermes -z <글> ... --usage-file <파일>`의 꼴만 흉내 낸다.

무엇을 할지는 환경 변수 `FAKE_HERMES`로 정한다.
ok: 입력에 맞는 모양의 답 / bad: 모양이 틀린 JSON / text: JSON이 아닌 글 / exit: 1로 끝남 / hang: 끝나지 않음
`FAKE_HERMES_SLEEP`을 주면 그만큼 쉬었다가 답한다.
"""
import json
import os
import sys
import time


def answer(task_input):
    if set(task_input) == {"task_id", "kanji"}:
        # card_agent. 도구를 부르지 않고 보고만 한다.
        return {"summary": f"{task_input['kanji']} 카드를 보았다", "words_checked": 0}
    if "original" in task_input:
        return {
            "kind": "설명", "words": [], "covers": {"kanji": [], "words": []},
            "body": f"# {task_input['slug']}\n종류: 설명\n다루는 것: {task_input['slug']}\n\n## 하나씩\n정리한 글",
            "additions": [],
        }
    if "examples" in task_input and "note" in task_input:
        # check_grammar_example. 모두 맞다고 한다.
        return {"examples": [{"ref": row["ref"], "ok": True, "reason": ""} for row in task_input["examples"]]}
    if "items" in task_input and "note" in task_input and "count" in task_input["items"][0]:
        # grammar_example. 문형의 글을 그대로 넣은 문장을 count개 쓴다.
        return {"examples": [
            {"ref": row["ref"], "sentence": f"{number}{row['pattern']}。", "pieces": [[f"{number}{row['pattern']}。", ""]],
             "korean": "예문"}
            for row in task_input["items"] for number in range(row["count"])
        ]}
    if "items" in task_input and "note" in task_input and "theme" not in task_input["items"][0]:
        # grammar_detail. 한자 표기도 후리가나도 찾지 못했다고 한다.
        return {"items": [{"ref": row["ref"], "kanji": [], "furigana": []} for row in task_input["items"]]}
    if "items" in task_input and "note" in task_input:
        # check_grammar. 첫 문형의 뜻을 의심한다.
        return {"suspects": [
            {"ref": row["ref"], "field": "meaning", "reason": "다른 문형의 뜻으로 보인다", "suggestion": "제안"}
            for row in task_input["items"][:1]
        ]}
    if "pairs" in task_input:
        # recheck_relations. 첫 짝은 지우고 나머지는 남긴다.
        return {"pairs": [
            {"ref": row["ref"], "verdict": "지움" if row["ref"] == 1 else "남김", "kind": "", "note": "차이", "reason": "까닭"}
            for row in task_input["pairs"]
        ]}
    if "seeds" in task_input:
        return {"items": [{"surface": "説明", "reading": "せつめい", "glosses": ["설명"], "reason": "씨앗과 같은 주제"}]}
    if "senses" in task_input:
        return {"glosses": ["가짜 뜻"], "unsure": False}
    if set(task_input) == {"surface"}:
        # verify_word. 웹을 찾지 않으므로 늘 찾지 못했다고 한다.
        return {"exists": False, "reading": "", "pos": "", "glosses": [], "evidence": [], "reason": "가짜 hermes는 웹을 찾지 않는다"}
    if "sources" in task_input:
        return {"result": "merged", "glosses": [g for s in task_input["sources"] for g in s["glosses"]][:1], "note": ""}
    if "categories" in task_input:
        return {
            "assign": [{"ref": row["ref"], "categories": task_input["categories"][:1]} for row in task_input["words"]],
            "suggest": [{"name": "새 주제", "refs": [row["ref"] for row in task_input["words"][:2]]}],
        }
    if "kanji" in task_input and "on" in task_input["kanji"][0]:
        # kanji_readings. 후보의 첫 음과 첫 훈을 고른다.
        return {"readings": [
            {"char": row["char"], "on": row["on"][:1], "kun": row["kun"][:1]} for row in task_input["kanji"]
        ]}
    if "words" not in task_input:
        return {"meanings": [
            {"char": row["char"], "meaning": f"뜻 {(row['korean'] or ['음'])[0]}", "unsure": not row["korean"]}
            for row in task_input["kanji"]
        ]}
    if "pos" in task_input["words"][0] and "candidates" not in task_input["words"][0]:
        # 줄마다 써 달라는 수(`count`)만큼, 서로 다른 문장을 쓴다.
        ends = [("だ。", "だ。"), ("です。", "です。"), ("だった。", "だった。")]
        return {"examples": [{
            "ref": row["ref"], "sentence": f"{row['surface']}{end}", "reading": f"{row['reading']}{read}",
            "korean": f"{(row['glosses'] or ['그것'])[0]}이다.", "form": row["surface"], "unsure": False,
        } for row in task_input["words"] for end, read in ends[:row.get("count", 1)]]}
    if "candidates" in task_input["words"][0]:
        return {"words": [{
            "ref": row["ref"], "others": [],
            "relations": [{"id": c["id"], "kind": "유의", "note": "차이"} for c in row["candidates"][:1]],
        } for row in task_input["words"]]}
    if "cards" in task_input:
        return {"suspects": [
            {"ref": row["ref"], "field": "gloss", "reason": "뜻이 다른 단어의 것으로 보인다", "suggestion": "제안"}
            for row in task_input["words"][:1]
        ]}
    return {"words": [
        {"ref": row["ref"], "types": [{"char": k["char"], "type": "훈독"} for k in row["kanji"]], "unsure": False}
        for row in task_input["words"]
    ]}


def main():
    args = sys.argv[1:]
    if os.environ.get("FAKE_HERMES_ARGS"):
        with open(os.environ["FAKE_HERMES_ARGS"], "w", encoding="utf-8") as stream:
            json.dump(args, stream, ensure_ascii=False)
    prompt = args[args.index("-z") + 1]
    usage_file = args[args.index("--usage-file") + 1]
    mode = os.environ.get("FAKE_HERMES", "ok")
    if mode == "hang":
        time.sleep(600)
    time.sleep(float(os.environ.get("FAKE_HERMES_SLEEP", "0")))
    with open(usage_file, "w", encoding="utf-8") as stream:
        json.dump({"total_including_auxiliary": {"total_tokens": int(os.environ.get("FAKE_HERMES_TOKENS", "1000"))}}, stream)
    if mode == "exit":
        print("모델에 닿지 못했다", file=sys.stderr)
        sys.exit(1)
    if mode == "text":
        print("답은 다음과 같습니다")
    elif mode == "bad":
        print(json.dumps({"wrong": True}))
    else:
        task_input = json.loads(prompt.rsplit("\n입력\n", 1)[1])
        print(json.dumps(answer(task_input), ensure_ascii=False))


if __name__ == "__main__":
    main()
