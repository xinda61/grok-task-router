# grok-task-router

用 Grok 给本地的多个智能体当“派活的人”：输入一句任务，它判断难度，选谁执行、谁校验，并生成一份可以直接粘贴给执行方的任务书。

A tiny CLI that uses the Grok API to triage a task (easy / medium / hard), pick an executor and a different verifier from your local agents, and write a ready-to-paste task brief.

## 为什么做这个

我电脑上装了 dsh、ZCode、WorkBuddy 三个智能体，想让它们按“计划 → 执行 → 校验”协作。难点是每次派活都要手写背景和验收标准，执行方又看不到之前的对话。这个小工具把这一步交给 Grok 来做。规则来自我的另一个仓库 [duo-zhinengti-peizhi](https://github.com/xinda61/duo-zhinengti-peizhi) 里的《分工规则》。

## 用法

需要 Python 3.8 以上，不用装任何依赖。

```bash
export XAI_API_KEY="你的 key"        # Windows PowerShell: $env:XAI_API_KEY="你的 key"
python router.py "把日志脚本改成按天切分，别动 config.yaml"
```

输出是一份 Markdown 任务书：难度、执行方、校验方、步骤、完成标准、不能动的东西、交回格式。

可选参数：

- `--agents dsh,ZCode,WorkBuddy` 团队成员，至少两个
- `--model grok-4.7` 模型名，也可以用环境变量 `GROK_MODEL`
- `--json` 输出 JSON，方便接到别的脚本里

## 它保证的几件事

- 执行方和校验方不会是同一个，模型给错了就直接报错，不悄悄改。
- 难度为“困难”的任务一律标记为先给用户看计划。
- API Key 只从环境变量读，不写入文件。

## 测试

```bash
python -m unittest discover -s tests -v
```

测试用本地假服务器代替 Grok API，不需要 key，也不联网。

## 目前的状态

- 离线测试全部通过。
- **还没有用真实的 Grok API Key 跑过**。请求格式按 xAI 的 Responses API（`POST /v1/responses`）写的，默认模型名 `grok-4.7` 可能需要按你账号实际可用的模型调整。
- 它只生成任务书，不会自己去启动智能体。把任务书粘贴给对应的智能体仍然是手动的。

## License

MIT
