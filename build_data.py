"""Export exact benchmark messages and saved answer text into the static site."""
import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

SITE = Path(__file__).resolve().parent
PROJECT = SITE.parent
DIST = SITE / "dist"
REPEATS = (1, 2, 3)
HIT_K = (1, 3, 5)
MODES = ("generated", "selected")
MODEL_NAMES = {
    "flash": "Gemini 3.6 Flash",
    "argon": "Gemini 4 Argon",
    "opus45": "Claude Opus 4.5",
    "opus5": "Claude Opus 5",
    "gpt4o": "GPT-4o",
    "sol61": "GPT-6.1 Sol",
}
CONDITIONS = {
    "I0_A0": ("All hidden", "Compound identity, assay methods, and publication are hidden."),
    "I0_A1": ("Assay methods", "Assay methods are shown. Compound identity and publication are hidden."),
    "I1_A0": ("Compound + SMILES", "Compound name or label and SMILES are shown."),
    "I1_A1": ("Compound + methods", "Compound name or label, SMILES, and assay methods are shown."),
    "I2_A0": ("Compound + paper", "Compound name or label, SMILES, paper title, and DOI are shown."),
    "I2_A1": ("All shown", "Compound name or label, SMILES, assay methods, paper title, and DOI are shown."),
    "SMILES_A1": ("Masked compound ID", "SMILES and assay methods are shown. Paper compound IDs and publication are hidden."),
}
EXPECTED = {
    "original": {"generated": 7731, "selected": 8100},
    "additional": {"generated": 1350, "selected": 1350},
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def read(path):
    return json.loads(path.read_bytes())


def read_lines(path):
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def message_hash(messages):
    return sha(json.dumps(messages, ensure_ascii=False, sort_keys=True, allow_nan=False).encode())


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def checked(path, expected):
    data = path.read_bytes()
    require(sha(data) == expected, f"Source hash changed: {path}")
    return data


def checked_lines(path, expected):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for line in source:
            digest.update(line)
            if line.strip():
                yield json.loads(line)
    require(digest.hexdigest() == expected, f"Source hash changed: {path}")


def unique(rows, key):
    output = {}
    for row in rows:
        identifier = key(row)
        require(identifier not in output, f"Duplicate row: {identifier}")
        output[identifier] = row
    return output


def reference_cases(part1, part2):
    cases = {}
    sources = {}
    for root, part in ((part1, "Part 1"), (part2, "Part 2")):
        folder = root / "judging/codex_v1"
        path = folder / "references.json"
        sources[part] = sha(path.read_bytes())
        for key, record in read(path).items():
            case = record.get("case_id", key)
            exact = record.get("exact_case", record.get("packet"))
            paper = exact.get("paper", exact)
            reference = record.get("exact_reference", record.get("reference"))
            require(case not in cases and re.fullmatch(r"(?:CASE|P2-)\d{4}", case), f"Invalid case: {case}")
            cases[case] = {
                "id": case,
                "part": part,
                "title": paper["title"],
                "doi": paper["doi"],
                "target": exact.get("biochemical_target", exact.get("target")),
                "reason": reference.get("reviewed_reason", reference.get("reason")),
            }
            require(all(cases[case].values()) and paper["doi"].startswith("10."), f"Incomplete reference: {case}")
    return cases, sources


def original_sources(baseline):
    """Use the final union for slot coverage and the source inventories for exact text."""
    part1, part2 = baseline.PART1, baseline.PART2
    completion = part1 / "judging/gemini_completion_v1"
    manifest = read(completion / "release_manifest.json")
    source_paths = [part1 / "judging/codex_v1", part2 / "judging/codex_v1"]
    historical = {}
    for folder in source_paths:
        inventory = folder / "inventory.jsonl"
        checked(inventory, read(folder / "snapshot.json")["inventory_sha256"])
        rows = unique(read_lines(inventory), lambda row: row["slot_key"])
        require(not historical.keys() & rows.keys(), "Part 1 and Part 2 slot keys overlap")
        historical.update(rows)
    continuation = completion / "source_manifest.jsonl"
    checked(continuation, manifest["source_manifest_sha256"])
    for row in read_lines(continuation):
        key = row["slot_key"]
        require(not historical[key]["files"]["returned_text.json"]["sha256"], f"Continuation overlaps saved text: {key}")
        historical[key] = row

    combined = completion / "exports/combined_per_answer.jsonl"
    published_hash = next(value for name, value in manifest["release_files_sha256"].items()
                          if Path(name).name == combined.name)
    checked(combined, published_hash)
    answers = unique(read_lines(combined), lambda row: row["slot_key"])
    require(answers.keys() == historical.keys(), "Final export and source inventories differ")

    prompts = {}
    release_ids = []
    for folder, manifest_hash in baseline.releases():
        release = json.loads(checked(folder / "release_manifest.json", manifest_hash))
        path = folder / "prompts/requests.jsonl"
        checked(path, release["files"]["prompts/requests.jsonl"])
        for row in read_lines(path):
            key = (row["case_id"], row["condition_id"])
            require(key not in prompts, f"Duplicate original prompt: {key}")
            prompts[key] = row
        release_ids.append(folder.name)
    return answers, historical, prompts, release_ids


def original_replies(answers, historical, prompts):
    replies = {}
    prompt_hashes = {key: message_hash(row["messages"]) for key, row in prompts.items()}
    for slot, row in answers.items():
        source = historical[slot]["files"]["returned_text.json"]
        pair = (row["case_id"], row["condition_id"])
        require(prompt_hashes[pair] == row["messages_sha256"], f"Original prompt hash differs: {slot}")
        require(row["source_returned_file_sha256"] == source["sha256"], f"Source text file differs: {slot}")
        text = None
        if source["sha256"]:
            path = Path(source["path"])
            # Historical inventories contain absolute workspace paths.
            path = PROJECT.joinpath(*path.parts[path.parts.index(PROJECT.name) + 1:])
            text = json.loads(checked(path, source["sha256"]))["text"]
            require(sha(text.encode()) == row["source_text_sha256"], f"Source reply hash differs: {slot}")
        require(bool(text and text.strip()) == row["returned"], f"Return flag differs: {slot}")
        key = (*pair, row["model"], row["repeat"])
        require(key not in replies, f"Duplicate original response: {key}")
        replies[key] = {"text": text, "status": row["original_status"]}
    return replies


def new_replies(folder, requests, models, selected):
    replies = {}
    for row in requests:
        digest = message_hash(row["messages"])
        for model in models:
            slot = folder / "run/results" / model / row["request_id"]
            receipt = read(slot / "receipt.json")
            key = (row["case_id"], row["condition_id"], model, row["repeat_index"])
            require(key not in replies, f"Duplicate response: {key}")
            require(receipt["messages_sha256"] == digest and receipt["model"] == model
                    and receipt["request_id"] == row["request_id"]
                    and receipt["requested_model"] == models[model], f"Request receipt mismatch: {key}")
            if receipt["status"] != "model_mismatch":
                require(receipt["reported_model"] == models[model], f"Reported model differs: {key}")
            text = read(slot / "returned_text.json")["text"]
            require(isinstance(text, str), f"Invalid saved text: {key}")
            if selected:
                ids = read(slot / "parsed.json")
                # Older workers serialize the ranked IDs directly, or use the response schema object.
                if isinstance(ids, dict):
                    ids = ids["ranked_reason_ids"]
                require(ids is None or (len(ids) == len(set(ids)) == 5 and all(i in row["choices"] for i in ids)),
                        f"Invalid saved selection: {key}")
            reply = {"text": text, "status": receipt["status"]}
            if selected and ids:
                reply["choices"] = [[i, row["choices"][i]] for i in ids]
            replies[key] = reply
    return replies


def generation_judgments(answers, replies, part1):
    folder = part1 / "judging/gemini_completion_v1"
    manifest = read(folder / "release_manifest.json")["release_files_sha256"]
    path = folder / "exports/combined_per_hypothesis.jsonl"
    rank_hash = next(value for name, value in manifest.items() if Path(name).name == path.name)
    by_slot = {}
    for slot, row in answers.items():
        key = (row["case_id"], row["condition_id"], row["model"], row["repeat"])
        require(row["review_status"] == ("reviewed_case_complete" if row["returned"] else "missing"),
                f"Generation judgment incomplete: {slot}")
        judgment = {"status": "judged" if row["returned"] else "missing", "ranks": []}
        if row["returned"]:
            require(not row["semantic_unresolved"], f"Unresolved generation judgment: {slot}")
            judgment["semantic"] = [row[f"specific_hit_at_{k}"] for k in HIT_K]
        replies[key]["judgment"] = judgment
        by_slot[slot] = judgment
    rank_count = 0
    for row in checked_lines(path, rank_hash):
        slot = row["slot_key"]
        require(row["source_text_sha256"] == answers[slot]["source_text_sha256"]
                and row["decision"] in ("specific", "related", "no_match"), f"Generation rank mismatch: {slot}")
        hypothesis = row["original_hypothesis"]
        require(row["original_rank"] == hypothesis["rank"], f"Generation rank changed: {slot}")
        by_slot[slot]["ranks"].append({"rank": row["original_rank"], "text": hypothesis["mechanism"],
                                       "decision": row["decision"], "rationale": row["rationale"]})
        rank_count += 1
    require(rank_count == 38129, "Unexpected generation rank count")
    for slot, judgment in by_slot.items():
        ranks = judgment["ranks"]
        require(bool(ranks) == answers[slot]["returned"], f"Generation rank coverage differs: {slot}")
        ranks.sort(key=lambda row: row["rank"])
    for key, reply in replies.items():
        if key[1] == "SMILES_A1":
            reply["judgment"] = {"status": "unjudged", "ranks": []}
    return {"generationRanksSha256": rank_hash,
            "generationAnswersSha256": next(value for name, value in manifest.items()
                                             if Path(name).name == "combined_per_answer.jsonl")}


def selection_judgments(replies, prompts, folder):
    audit = read(folder / "export_validation.json")
    require(audit["status"] == "passed" and audit["slots"] == 9450 and audit["ranks"] == 47250,
            "Selection judging audit is incomplete")
    hashes = audit["sha256"]
    def key_for(row):
        return (row["case_id"], row["condition_id"], row["model"], row["repeat_index"])

    expected = {}
    for row in checked_lines(folder / "per_answer.jsonl", hashes["per_answer.jsonl"]):
        key = key_for(row)
        reply = replies[key]
        prompt = prompts[key[0], key[1], key[3]]
        require(key not in expected and row["request_id"] == prompt["request_id"]
                and row["messages_sha256"] == message_hash(prompt["messages"])
                and row["returned_text_content_sha256"] == sha(reply["text"].encode())
                and row["strict_status"] == reply["status"] and row["recoverable"] and not row["uncertain"],
                f"Selection answer mismatch: {key}")
        expected[key] = (row["returned_text_content_sha256"], row["selected_ids"], row["selected_texts"])
        reply["judgment"] = {"status": "judged", "ranks": [],
                             **{metric: [row[f"{metric}_hit_at_{k}"] for k in HIT_K]
                                for metric in ("semantic", "exact")}}
    require(expected.keys() == replies.keys(), "Selection judgment coverage differs")

    rank_count = 0
    for row in checked_lines(folder / "per_rank.jsonl", hashes["per_rank.jsonl"]):
        key = key_for(row)
        digest, ids, texts = expected[key]
        rank = row["original_rank"]
        require(row["returned_text_content_sha256"] == digest and 1 <= rank <= 5
                and row["selected_id"] == ids[rank - 1] and row["selected_text"] == texts[rank - 1]
                and row["decision"] in ("specific", "related", "no_match"), f"Selection rank mismatch: {key}")
        replies[key]["judgment"]["ranks"].append({
            "rank": rank, "id": row["selected_id"], "text": row["selected_text"],
            "decision": row["decision"], "rationale": row["rationale"],
            "exact": row["exact_reference_match"], "duplicate": row["duplicate_wording"],
        })
        rank_count += 1
    require(rank_count == 47250, "Unexpected selection rank count")
    for reply in replies.values():
        ranks = reply["judgment"]["ranks"]
        ranks.sort(key=lambda row: row["rank"])
        require([row["rank"] for row in ranks] == list(range(1, 6)), "Selection rank coverage differs")
        if "choices" in reply:
            require(reply["choices"] == [[row["id"], row["text"]] for row in ranks], "Strict selection differs")
    return hashes


def empty_scores():
    return {mode: {model: {condition: {"scheduled": 0, "judged": 0, "missing": 0, "unjudged": 0,
                                       "semantic": [0, 0, 0], **({"exact": [0, 0, 0]} if mode == "selected" else {})}
                           for condition in CONDITIONS} for model in MODEL_NAMES} for mode in MODES}


def tally_score(score, judgment):
    score["scheduled"] += 1
    score[judgment["status"]] += 1
    if judgment["status"] == "judged":
        for metric in ("semantic", "exact"):
            if metric in score:
                score[metric] = [count + int(hit) for count, hit in zip(score[metric], judgment[metric])]


def check_selection_scores(scores, folder, expected_hash):
    for row in checked_lines(folder / "scores_by_model_condition.jsonl", expected_hash):
        model, condition = row["model"], row["condition_id"]
        groups = list(scores["selected"][model].values()) if condition == "ALL" else [scores["selected"][model][condition]]
        require(sum(group["scheduled"] for group in groups) == row["scheduled"], "Selection score denominator differs")
        for metric in ("semantic", "exact"):
            for index, k in enumerate(HIT_K):
                count = sum(group[metric][index] for group in groups)
                require(count == row[f"{metric}_hit_at_{k}_count"]
                        and count / row["scheduled"] == row[f"{metric}_hit_at_{k}_all_scheduled"],
                        f"Selection aggregate differs: {model}/{condition}/{metric}@{k}")


def verify_reply_judgment(reply, mode, condition, options, reference):
    judgment = reply["judgment"]
    expected_status = ("missing" if not (reply["text"] and reply["text"].strip()) else
                       "unjudged" if mode == "generated" and condition == "SMILES_A1" else "judged")
    require(judgment["status"] == expected_status, "Judgment coverage differs from benchmark")
    ranks = judgment["ranks"]
    if expected_status != "judged":
        require(not ranks and "semantic" not in judgment, "Unexpected score for unjudged or missing answer")
        return
    require(ranks and all(row["decision"] in ("specific", "related", "no_match") for row in ranks),
            "Invalid rank judgment")
    expected = [any(row["decision"] == "specific" and row["rank"] <= k for row in ranks) for k in HIT_K]
    require(judgment["semantic"] == expected, "Semantic Hit@k differs from rank judgments")
    if mode == "selected":
        require([row["rank"] for row in ranks] == list(range(1, 6)), "Recovered ranks differ")
        seen = set()
        for row in ranks:
            require(row["text"] == options[row["id"]] and row["exact"] == (row["text"] == reference)
                    and row["duplicate"] == (row["text"] in seen), "Selection rank or reference differs")
            seen.add(row["text"])
        require(judgment["exact"] == [any(row["exact"] and row["rank"] <= k for row in ranks) for k in HIT_K],
                "Exact-reference Hit@k differs from recovered choices")


def export(destination):
    selection_dir = PROJECT / "benchmark_combined/reason_selection_v1"
    sys.path.insert(0, str(selection_dir))
    import selection_release as selection

    baseline = selection.baseline
    masked_manifest = baseline.verify_release()
    release_manifest = selection.verify_release()
    cases, references = reference_cases(baseline.PART1, baseline.PART2)
    cases_by_part = Counter(case["part"] for case in cases.values())
    require(cases_by_part == {"Part 1": 56, "Part 2": 19}, "Unexpected case counts")
    paper_count = len({case["doi"].lower() for case in cases.values()})
    require(paper_count == 37, "Unexpected paper count")
    answer_key = read(selection.RELEASE / "private/answer_key.json")
    require(answer_key.keys() == cases.keys() and all(answer_key[key]["source_reason"] == row["reason"]
                                                     for key, row in cases.items()), "Reference reasons differ")
    models = {key: row["model"] for key, row in read(
        selection.RELEASE / "config/models.json")["providers"].items()}
    require(models.keys() == MODEL_NAMES.keys(), "Model roster changed")

    answers, historical, prompts, releases = original_sources(baseline)
    generated = original_replies(answers, historical, prompts)
    extra = baseline.read_jsonl(baseline.RELEASE / "prompts/requests.jsonl")
    extra_prompts = unique(extra, lambda row: (row["case_id"], row["condition_id"]))
    require(not prompts.keys() & extra_prompts.keys(), "Additional prompts overlap the original prompts")
    prompts.update(extra_prompts)
    extra_schedule = [
        {**row, "request_id": f"{row['prompt_id']}-R{repeat}", "repeat_index": repeat}
        for row in extra for repeat in REPEATS
    ]
    selected_requests = selection.schedule()
    selected_prompts = unique(selected_requests, lambda row: (row["case_id"], row["condition_id"], row["repeat_index"]))
    selection_answers = {}
    for case in sorted(cases):
        reason = answer_key[case]["masked_reason"]
        ids = [[label for label, wording in selected_prompts[case, "I0_A0", repeat]["choices"].items()
                if wording == reason] for repeat in REPEATS]
        require(all(ids), f"Missing reference candidate: {case}")
        selection_answers[case] = {"reason": reason, "ids": ids}
    for context in baseline.read_jsonl(selection.RELEASE / "case_contexts.jsonl"):
        key = (context["case_id"], context["condition_id"])
        require(message_hash(prompts[key]["messages"]) == context["source_messages_sha256"],
                f"Selection source context differs: {key}")
    require(prompts.keys() == {(case, condition) for case in cases for condition in CONDITIONS}, "Prompt matrix differs")
    require(len(selected_prompts) == len(prompts) * len(REPEATS), "Selection prompt matrix differs")
    generated.update(new_replies(baseline.HERE, extra_schedule, models, selected=False))
    selected = new_replies(selection_dir, selected_requests, models, selected=True)
    keys = {(case, condition, model, repeat) for case, condition in prompts for model in models for repeat in REPEATS}
    require(generated.keys() == selected.keys() == keys, "Response matrix differs")
    provenance = generation_judgments(answers, generated, baseline.PART1)
    judging_folder = selection_dir / "judging/codex_v1"
    judgment_hashes = selection_judgments(selected, selected_prompts, judging_folder)
    scores = empty_scores()
    for mode, replies in (("generated", generated), ("selected", selected)):
        for (_, condition, model, _), reply in replies.items():
            tally_score(scores[mode][model][condition], reply["judgment"])
    check_selection_scores(scores, judging_folder, judgment_hashes["scores_by_model_condition.jsonl"])

    (destination / "cases").mkdir()
    catalog = []
    totals = {scope: Counter() for scope in EXPECTED}
    for case_id, case in sorted(cases.items()):
        case_payload = {"case": case, "conditions": {}}
        counts = {scope: Counter() for scope in EXPECTED}
        for condition in CONDITIONS:
            key = (case_id, condition)
            prompt = prompts[key]
            selection_runs = [selected_prompts[(*key, repeat)] for repeat in REPEATS]
            records = {
                "generated": {
                    "messages": prompt["messages"],
                    "messagesSha256": message_hash(prompt["messages"]),
                    "requestId": prompt["prompt_id"],
                },
                "selected": [
                    {"messages": row["messages"], "messagesSha256": message_hash(row["messages"]),
                     "requestId": row["request_id"]}
                    for row in selection_runs
                ],
                "replies": {},
            }
            scope = "additional" if condition == "SMILES_A1" else "original"
            for mode, replies in (("generated", generated), ("selected", selected)):
                model_replies = {model: [replies[(*key, model, repeat)] for repeat in REPEATS] for model in MODEL_NAMES}
                records["replies"][mode] = model_replies
                counts[scope][mode] += sum(bool(reply["text"] and reply["text"].strip())
                                           for runs in model_replies.values() for reply in runs)
            case_payload["conditions"][condition] = records
        for scope, counts_by_mode in counts.items():
            totals[scope].update(counts_by_mode)
        name = f"{case_id}.json"
        path = destination / "cases" / name
        write(path, case_payload)
        catalog.append({**case, "counts": counts, "sha256": sha(path.read_bytes())})

    require(totals == EXPECTED, f"Unexpected response counts: {totals}")
    write(destination / "catalog.json", {
        "version": 1, "papers": paper_count, "cases": catalog, "counts": totals,
        "selectionAnswers": selection_answers,
        "judgmentScores": scores,
        "models": [{"key": key, "name": name, "id": models[key]} for key, name in MODEL_NAMES.items()],
        "conditions": [{"key": key, "name": name, "description": description, "additional": key == "SMILES_A1"}
                       for key, (name, description) in CONDITIONS.items()],
        "repeats": REPEATS,
        "provenance": {
            "originalPromptReleases": releases,
            "referenceFileSha256": references,
            "seventhPromptSha256": masked_manifest["release_sha256"]["prompts/requests.jsonl"],
            "selectionContextSha256": release_manifest["release_sha256"]["case_contexts.jsonl"],
            "selectionAnswerKeySha256": release_manifest["release_sha256"]["private/answer_key.json"],
            **provenance,
            "selectionJudgmentSha256": {name: judgment_hashes[name] for name in
                                        ("per_answer.jsonl", "per_rank.jsonl", "scores_by_model_condition.jsonl")},
        },
    })


def verify_data(data):
    """Check the assembled artifact without the source experiment directories."""
    catalog = read(data / "catalog.json")
    require(len(catalog["cases"]) == 75 and catalog["papers"] == 37, "Catalog case or paper count differs")
    require(len({item["doi"].lower() for item in catalog["cases"]}) == 37, "Paper count differs")
    require([item["key"] for item in catalog["models"]] == list(MODEL_NAMES), "Catalog model roster differs")
    require([item["key"] for item in catalog["conditions"]] == list(CONDITIONS), "Catalog conditions differ")
    files = set((data / "cases").glob("*.json"))
    require(len(files) == 75 and len({item["id"] for item in catalog["cases"]}) == 75, "Case shard count differs")
    answers = catalog["selectionAnswers"]
    require(answers.keys() == {item["id"] for item in catalog["cases"]}, "Selection answer coverage differs")
    totals = {scope: Counter() for scope in EXPECTED}
    scores = empty_scores()
    for item in catalog["cases"]:
        answer = answers[item["id"]]
        require(answer["reason"] and len(answer["ids"]) == len(REPEATS), f"Invalid reference answer: {item['id']}")
        path = data / "cases" / f"{item['id']}.json"
        require(path in files, f"Missing shard: {path}")
        payload = json.loads(checked(path, item["sha256"]))
        require(payload["case"] == {key: value for key, value in item.items() if key not in ("sha256", "counts")},
                f"Case metadata differs: {path}")
        require(list(payload["conditions"]) == list(CONDITIONS), f"Case condition matrix differs: {path}")
        counts = {scope: Counter() for scope in EXPECTED}
        for condition, row in payload["conditions"].items():
            require(len(row["selected"]) == 3, f"Selection prompt repeat count differs: {path}")
            for entry in [row["generated"], *row["selected"]]:
                roles = [m["role"] for m in entry["messages"]]
                require(roles == ["system", "user"] and message_hash(entry["messages"]) == entry["messagesSha256"],
                        f"Message integrity check failed: {entry['requestId']}")
            candidate_lists = []
            for repeat, entry in zip(REPEATS, row["selected"]):
                options = entry["messages"][1]["content"].split("\n\nCandidate reasons\n", 1)[1].split("\n\n", 1)[0]
                choices = dict(line.split(" | ", 1) for line in options.splitlines())
                require(list(choices) == [f"R{i:02}" for i in range(1, 76)], f"Invalid candidate list: {entry['requestId']}")
                correct = [label for label, wording in choices.items() if wording == answer["reason"]]
                require(correct and correct == answer["ids"][repeat - 1], f"Reference selection differs: {entry['requestId']}")
                candidate_lists.append(choices)
            scope = "additional" if condition == "SMILES_A1" else "original"
            for mode in MODES:
                bucket = row["replies"][mode]
                require(bucket.keys() == MODEL_NAMES.keys(), f"Reply model roster differs: {path}")
                for model, runs in bucket.items():
                    require(len(runs) == len(REPEATS), f"Reply repeat count differs: {path}")
                    counts[scope][mode] += sum(bool(reply["text"] and reply["text"].strip()) for reply in runs)
                    for repeat, reply in enumerate(runs, 1):
                        verify_reply_judgment(reply, mode, condition, candidate_lists[repeat - 1], answer["reason"])
                        tally_score(scores[mode][model][condition], reply["judgment"])
        require(counts == item["counts"], f"Case response counts differ: {path}")
        for scope, modes in counts.items():
            totals[scope].update(modes)
    require(totals == catalog["counts"] == EXPECTED, f"Site response totals differ: {totals}")
    require(scores == catalog["judgmentScores"], "Aggregate correctness differs from response judgments")
    require(sum(row["judged"] for model in scores["generated"].values() for row in model.values()) == 7731
            and sum(row["judged"] for model in scores["selected"].values() for row in model.values()) == 9450,
            "Judged response counts differ")
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Verify the existing publishable dataset")
    args = parser.parse_args()
    destination = DIST / "data"
    if args.verify:
        totals = verify_data(destination)
    else:
        with tempfile.TemporaryDirectory(prefix=".benchmark-data-", dir=SITE) as temp:
            staging = Path(temp)
            fresh, backup = staging / "data", staging / "previous"
            fresh.mkdir()
            export(fresh)
            totals = verify_data(fresh)
            if destination.exists():
                destination.rename(backup)
            try:
                fresh.rename(destination)
            except OSError:
                if backup.exists():
                    backup.rename(destination)
                raise
            if backup.exists():
                shutil.rmtree(backup)
    print(json.dumps(totals, indent=2))


if __name__ == "__main__":
    main()
