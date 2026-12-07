#!/usr/bin/env python3
"""grok-task-router: 用 Grok 判断任务难度，并为本地智能体生成任务书。

只用 Python 标准库。API Key 从环境变量 XAI_API_KEY 读取，不写入任何文件。
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

DEFAULT_BASE_URL = "https://api.x.ai/v1"
DEFAULT_MODEL = "grok-4.7"
LEVELS = ("简单", "中等", "困难")

SYSTEM_PROMPT = """你是多智能体团队的主控。团队成员：{agents}。
收到一个任务后，只输出一个 JSON 对象，不要输出其他文字。字段：
- difficulty: "简单"、"中等"、"困难" 三选一。
  简单 = 一步能做完，改动小，做错了容易发现。
  中等 = 需要几步，涉及两三个文件，有明确验收标准。
  困难 = 需要设计方案，涉及多个模块，或做错了代价大。
- reason: 一句话说明为什么是这个难度。
- executor: 从团队成员里选一个来执行。
- verifier: 从团队成员里选一个来校验，不能和 executor 相同。
- steps: 字符串数组，执行步骤。简单任务可以只有一步。
- done_criteria: 字符串数组，逐条可检查的验收标准。
- do_not_touch: 字符串数组，不能动的东西。任务里没提就给空数组，不要编。
- ask_user_first: 布尔值。任务有两种以上理解、要删除或覆盖内容、
  要对外发送东西或花钱、或难度为困难时为 true。
"""


def call_grok(task, agents, base_url, model, api_key, timeout=60):
    """调用 Grok 的 Responses API，返回模型输出的文本。"""
    body = json.dumps({
        "model": model,
        "instructions": SYSTEM_PROMPT.format(agents="、".join(agents)),
        "input": task,
    }).encode("utf-8")
    req = urllib.request.Request(
        base_url.rstrip("/") + "/responses",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + api_key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError("Grok API 返回 HTTP %s: %s" % (e.code, detail))
    except urllib.error.URLError as e:
        raise RuntimeError("连不上 Grok API: %s" % e.reason)
    return extract_text(data)


def extract_text(data):
    """从 Responses API 的返回里取出文本。也兼容 chat completions 的形状。"""
    if isinstance(data.get("output_text"), str):
        return data["output_text"]
    parts = []
    for item in data.get("output", []):
        for c in item.get("content", []) or []:
            if c.get("type") in ("output_text", "text") and c.get("text"):
                parts.append(c["text"])
    if parts:
        return "".join(parts)
    choices = data.get("choices") or []
    if choices:
        return choices[0].get("message", {}).get("content", "")
    raise RuntimeError("返回里没有找到文本内容")


def parse_plan(text, agents):
    """解析并检查模型给的计划。不合规就报错，不悄悄修正。"""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("模型没有返回 JSON")
    plan = json.loads(text[start:end + 1])

    if plan.get("difficulty") not in LEVELS:
        raise ValueError("difficulty 不是 简单/中等/困难: %r" % plan.get("difficulty"))
    for role in ("executor", "verifier"):
        if plan.get(role) not in agents:
            raise ValueError("%s 不在团队成员里: %r" % (role, plan.get(role)))
    if plan["executor"] == plan["verifier"]:
        raise ValueError("执行方和校验方不能是同一个")
    for key in ("steps", "done_criteria"):
        if not isinstance(plan.get(key), list) or not plan[key]:
            raise ValueError("%s 不能为空" % key)
    plan.setdefault("do_not_touch", [])
    plan.setdefault("reason", "")
    # 困难任务一律先给用户看，不依赖模型自己判断
    plan["ask_user_first"] = bool(plan.get("ask_user_first")) or plan["difficulty"] == "困难"
    return plan


def render_brief(task, plan):
    """把计划渲染成可以直接粘贴给执行方的任务书。"""
    def bullets(items, empty="（无）"):
        return "\n".join("- " + str(i) for i in items) if items else empty

    lines = [
        "# 任务书",
        "",
        "**难度**：%s　**执行**：%s　**校验**：%s" % (
            plan["difficulty"], plan["executor"], plan["verifier"]),
        "",
        "> 判断理由：%s" % plan["reason"],
        "",
        "## 要做什么",
        task,
        "",
        "## 步骤",
        "\n".join("%d. %s" % (i + 1, s) for i, s in enumerate(plan["steps"])),
        "",
        "## 做到什么程度算完成",
        bullets(plan["done_criteria"]),
        "",
        "## 不能动的东西",
        bullets(plan["do_not_touch"]),
        "",
        "## 交回来的格式",
        "- 改了哪些文件",
        "- 怎么验证的",
        "- 还有什么没解决",
        "",
        "## 校验要求（给 %s）" % plan["verifier"],
        "- 对照上面的完成标准逐条检查，实际运行或打开结果",
        "- 不通过就退回给 %s，最多退两次，还不通过就停下来告诉用户" % plan["executor"],
    ]
    if plan["ask_user_first"]:
        lines = ["> ⚠️ 这个任务需要先给用户看计划，用户同意后再执行。", ""] + lines
    return "\n".join(lines) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description="用 Grok 判断任务难度并生成任务书")
    p.add_argument("task", help="任务描述")
    p.add_argument("--agents", default="dsh,ZCode,WorkBuddy",
                   help="团队成员，逗号分隔，至少两个")
    p.add_argument("--model", default=os.environ.get("GROK_MODEL", DEFAULT_MODEL))
    p.add_argument("--base-url", default=os.environ.get("XAI_BASE_URL", DEFAULT_BASE_URL))
    p.add_argument("--json", action="store_true", help="输出 JSON 而不是任务书")
    args = p.parse_args(argv)

    agents = [a.strip() for a in args.agents.split(",") if a.strip()]
    if len(agents) < 2:
        print("至少要两个智能体，才能做到执行和校验分开", file=sys.stderr)
        return 2
    api_key = os.environ.get("XAI_API_KEY")
    if not api_key:
        print("没有找到环境变量 XAI_API_KEY", file=sys.stderr)
        return 2
    try:
        text = call_grok(args.task, agents, args.base_url, args.model, api_key)
        plan = parse_plan(text, agents)
    except (RuntimeError, ValueError) as e:
        print("失败：%s" % e, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
    else:
        print(render_brief(args.task, plan), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
