"""Only declarative metadata is executable. Documents cannot register arbitrary code."""

import hashlib
import json
from .store import ROOT

TEAM = ROOT / "ai-workforce"
TOOLS = {
    "market": "analyze_market",
    "trend": "get_search_trends",
    "competition": "compare_competitors",
    "profit": "calculate_profit",
    "supply": "evaluate_supplier",
    "lead": "generate_product_report",
}


def configuration():
    digest = hashlib.sha256()

    def read(path):
        text = (TEAM / path).read_text("utf8")
        digest.update(text.encode())
        prefix, meta, body = text.split("---", 2)
        if prefix.strip() or not body.strip():
            raise ValueError
        return json.loads(meta)

    try:
        team = read("AGENTS.md")
        sop = read("sop/selection.md")
        sheets = read("templates/report.md")["sheets"]
        if (
            team["manual_review"] is not True
            or team["flow"] != "selection"
            or not team["version"]
        ):
            raise ValueError
        if (
            sorted(sop["parallel"]) != sorted(set(TOOLS) - {"lead"})
            or sop["final"] != "lead"
        ):
            raise ValueError
        if sorted(sop["reviewers"]) != ["admin", "manager"]:
            raise ValueError
        if (
            len(sheets) != 6
            or len(set(sheets)) != 6
            or any(not x or len(x) > 31 or set(x) & set("[]:*?/\\") for x in sheets)
        ):
            raise ValueError
        roles = []
        weights = {}
        for name in [*sop["parallel"], sop["final"]]:
            role = read(f"roles/{name}.md")
            skill = read(f"skills/{name}/SKILL.md")
            if (
                role["skill"] != name
                or role["mode"] != "read"
                or skill["name"] != name
                or not skill["description"]
                or not role["role"]
            ):
                raise ValueError
            if role["tool"] != TOOLS[name] or skill["tool"] != TOOLS[name]:
                raise ValueError
            w = skill["weight"]
            if type(w) is not int or not 0 <= w <= 100 or (name == "lead" and w):
                raise ValueError
            if name != "lead":
                weights[name] = w
            roles.append(
                dict(
                    role=role["role"],
                    tool=role["tool"],
                    task=skill["description"],
                    skill=name,
                )
            )
        if sum(weights.values()) != 100:
            raise ValueError
        return dict(
            version=team["version"],
            weights=weights,
            roles=roles,
            sheets=sheets,
            sop=sop,
            digest=digest.hexdigest(),
        )
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as e:
        raise ValueError("选品岗位、技能或流程配置校验失败，请联系管理员") from e
