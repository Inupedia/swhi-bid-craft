"""首页2按确认的读标结果和绑定模板生成目录、响应建议。"""
from collections import defaultdict, deque
import json
import re
from uuid import uuid4

from fastapi import HTTPException

from app.services.v2_read import ask


def key(text):
    return re.sub(r"^(?:第[一二三四五六七八九十百\d]+[章节篇]|[\d.]+[、.]?|[一二三四五六七八九十]+、)\s*", "", text).strip()


def differences(items, headings, template):
    specified = [v["title"] for v in items if v["kind"] == "heading"]
    planned = [key(v["title"]) for v in headings]
    original = [key(v["text"]) for v in template]
    notes = []
    if specified and template:
        missing = [x for x in specified if key(x) not in original]
        if missing:
            notes.append("模板未包含指定章节：" + "、".join(missing))
        extra = [v["text"] for v in template if key(v["text"]) not in {key(x) for x in specified}]
        if extra:
            notes.append("模板额外章节：" + "、".join(extra))
        positions = [original.index(key(x)) for x in specified if key(x) in original]
        if positions != sorted(positions):
            notes.append("模板顺序与招标文件指定顺序不一致")
    required = [x for x in specified if key(x) not in planned]
    if required:
        notes.append("当前目录缺少指定章节：" + "、".join(required))
    present = [planned.index(key(x)) for x in specified if key(x) in planned]
    if present != sorted(present):
        notes.append("当前目录偏离指定顺序")
    return notes


def assign_responses(lot, chapters, targets, skills=None):
    """按用户当前目录匹配一批条目。模型只引用本批编号，不接触或生成业务 ID。"""
    payload = {
        "标段": lot,
        "固定目录（编号、层级、标题）": [[i, c["level"], c["title"]] for i,c in enumerate(chapters, 1)],
        "待分配项": [
            [i, "评分项" if r["kind"] == "score" else "招标要求", r.get("points"), r["title"],
             r["value"] if r["value"] != r["title"] else ""]
            for i,r in enumerate(targets, 1)
        ],
    }
    if len(json.dumps(payload, ensure_ascii=False)) > 60000:
        raise HTTPException(422, "目录和本批条目过长，请精简目录标题或手动分配")
    answer = ask("""根据固定目录，为每条评分项和招标要求选择能直接响应其内容的章节。
待分配项依次为编号、类型、满分、名称、内容。根据上下级标题判断章节范围，优先选择具体子章节。
一项确实需要多处响应时可选多章。不得新增或修改章节。无合适章节、仅为目录页码或背景介绍时返回空数组，不得强行分配。
只返回 {"mapping":{"1":[2,3],"2":[]}}。键为本批条目编号，值为目录编号数组，均从 1 开始。每个条目必须出现一次。""",
                 payload, skills)
    links = answer.get("mapping") if isinstance(answer, dict) else None
    if not isinstance(links, dict) or set(links) != {str(i) for i in range(1, len(targets)+1)}:
        raise HTTPException(502, "AI 返回的条目编号不完整，请重试本批分配")
    mapping = {}
    for i,row in enumerate(targets, 1):
        refs = links[str(i)]
        if not isinstance(refs, list) or any(type(j) is not int or not 1 <= j <= len(chapters) for j in refs):
            raise HTTPException(502, "AI 引用了无效章节，请重试本批分配")
        mapping[row["id"]] = [chapters[j-1]["id"] for j in dict.fromkeys(refs)]
    return mapping


def start_automatic_plan(items, template, previous, version_id):
    """沿用同名章节的编号，让重新读标后仍能找回已编写的章节。"""
    chapters = recommend("", items, template)["chapters"]
    existing = defaultdict(deque)
    for c in previous.get("chapters", []):
        existing[c["title"]].append(c["id"])
    for c in chapters:
        if existing[c["title"]]:
            c["id"] = existing[c["title"]].popleft()
    if not chapters or len(chapters)>1000 or any(not c["title"].strip() for c in chapters):
        raise HTTPException(422, "目录为空、标题缺失或超过 1000 章，请检查读标目录或模板")
    note = ""
    if differences(items, chapters, template):
        note = "自动采用招标指定目录及其顺序，模板仅匹配同名章节。"
    return dict(chapters=chapters, mapping={}, note=note, version_id=version_id,
                automation=dict(ai=0, local=0, failed_batches=0, scopes={}))


def response_batch(targets, mapping):
    batch, size = [], 0
    for r in targets:
        if r["id"] in mapping:
            continue
        length = len(r["title"])+len(r["value"])
        if batch and (len(batch)>=32 or size+length>24000):
            break
        batch.append(r)
        size += length
    return batch


def local_links(row, chapters):
    title = key(row["title"])
    terms = set(re.findall(r"工期|进度|导流|度汛|防洪|质量|安全|环境|水土保持|组织机构|资源配置|施工部署|重难点|灌浆|混凝土|临时工程", title))
    if terms & {"工期", "进度"}:
        terms.update({"工期","进度"})
    return [c["id"] for c in chapters if (len(title)>=2 and title in c["title"])
            or any(word in c["title"] for word in terms)]


def distribute_batch(plan, batch, suggest):
    auto = plan["automation"]
    mapping = plan["mapping"]
    pending = []
    for row in batch:
        # 招标文件目录的页码行保留出处，不作为正文写作指令。
        if row["kind"]=="requirement" and re.fullmatch(
                r"第[一二三四五六七八九十百\d]+[章节篇].{1,140}(?:-\s*\d+\s*-|[.…]{2,}\s*\d+)\s*", row["value"].strip()):
            mapping[row["id"]] = []
            auto["scopes"][row["id"]] = "目录索引"
        else:
            pending.append(row)
    proposals = {}
    if pending and suggest:
        try:
            proposals = suggest(pending)
        except HTTPException as exc:
            if exc.status_code not in (422,502):
                raise
            auto["failed_batches"] += 1
    for row in pending:
        rid = row["id"]
        refs = proposals.get(rid)
        if refs:
            auto["ai"] += 1
        else:
            refs = local_links(row, plan["chapters"])
            if refs:
                auto["local"] += 1
            else:
                auto["scopes"][rid] = "全文核验"
        mapping[rid] = refs


def recommend(lot, items, template, ai=False,skills=None):
    specified = [r["title"] for r in items if r["kind"] == "heading"]
    targets = [r for r in items if r["kind"] in ("score","requirement")]
    chapters = []
    if specified:
        seed = [(t, 1, "招标指定") for t in specified]
    elif template:
        seed = [(r["text"], r["level"], "模板") for r in template]
    else:
        seed = [(title, 1, "建议") for title in ["工程概况", "施工总体部署", "施工方案与技术措施",
                "施工进度计划与工期保证措施", "质量管理体系与措施", "安全生产与环境保护"]]
        for r in targets:
            if r["kind"] == "score" and key(r["title"]) not in [key(x[0]) for x in seed]:
                seed.append((r["title"], 1, "评分项"))
    for title, level, origin in seed:
        depth = min(level, chapters[-1]["level"]+1 if chapters else 1)
        chapters.append(dict(id=str(uuid4()), title=title[:240], level=depth, origin=origin))

    mapping = {}
    if ai:
        payload = {"标段":lot, "允许重拟目录":not (specified or template),
                   "目录":[c["title"] for c in chapters],
                   "事实":[[i["title"], i["value"][:160]] for i in items if i["kind"]=="fact"],
                   "待分配项":[[r["title"], r["value"][:240]] for r in targets]}
        if len(str(payload)) > 60000:
            raise HTTPException(422, "当前材料超出单次建议上限，请先生成建议目录，再在评分响应矩阵中使用 AI 分批分配")
        answer = ask("""若允许重拟目录，按水利技术标要求和评分项完善标题，否则原样沿用目录。
匹配待分配项和目录，一项可映射多章，无匹配返回空数组。索引从0开始。
输出 {"titles":["工程概况","施工方案"],"mapping":[[1],[0,1],[]]}。
mapping 与待分配项等长、顺序一致，每项数组中的数字是输出标题对应的索引。""", payload,skills)
        titles = answer.get("titles")
        if not isinstance(titles, list) or not 0 < len(titles) <= 500 or any(
                not isinstance(t,str) or not t.strip() or len(t)>240 for t in titles):
            raise HTTPException(502, "模型目录无效，请重试或使用本地建议")
        if specified or template:
            if titles != payload["目录"]:
                raise HTTPException(502, "模型改变了指定目录，请重试或使用本地建议")
        else:
            chapters = [dict(id=str(uuid4()), title=t.strip(), level=1, origin="AI") for t in titles]
        links = answer.get("mapping")
        if not isinstance(links, list) or len(links) != len(targets) or not all(isinstance(x,list) for x in links):
            raise HTTPException(502, "模型返回的评分分配数量不符，请重试或使用本地建议")
        for row, indices in zip(targets, links):
            mapping[row["id"]] = list(dict.fromkeys(chapters[j]["id"] for j in indices
                                       if type(j) is int and 0 <= j < len(chapters)))
    else:
        for row in targets:
            mapping[row["id"]] = local_links(row, chapters)
    return {"chapters":chapters, "mapping":mapping, "note":""}
