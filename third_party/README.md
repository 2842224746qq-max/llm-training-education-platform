# 第三方代码说明

## LLaMA Factory —— `third_party/llamafactory/`

| 项目 | 内容 |
| --- | --- |
| 上游仓库 | <https://github.com/hiyouga/LLaMA-Factory> |
| 入库版本 | `v0.9.5-111-g6f0ec85c`（commit `6f0ec85c4aca070985c00aaf9f4984f6d84bc759`） |
| 许可证 | Apache License 2.0，见 `third_party/llamafactory/LICENSE` |
| 版权 | Copyright (c) 2024 hiyouga（及社区贡献者） |
| 入库时间 | 2026-12-16 |

### 为什么放在仓库里

平台的教学流程是「选基座模型 → 配 LoRA 参数 → 训练 → 加载适配器对话」，全部依赖
LLaMA Factory 的命令行（`llamafactory-cli train / api`）。把源码随项目一起入库，
换机器部署时不用再 clone、也不会因为上游更新把课堂环境改坏。

### 我们改了什么

**没有修改上游源码。** 平台只通过 `llamafactory-cli` 和它自带的
`data/dataset_info.json` 交互，需要的自定义都在平台侧完成（`backend/app/llamafactory.py`）。

为了控制仓库体积，入库时删掉了这些**非源码**内容：

- `.git/`（不引入嵌套仓库，避免被当成 submodule）
- `.venv/`、`__pycache__/`、`llamaboard_cache/`、`saves/`（运行时产物与缓存）
- `.claude/`、`.ai/`、`.agents/`（上游编辑器的辅助配置）

### 我们实际用到的部分

只用到上游能力的一小部分（挑的是实现简单、显存开销小的）：

| 用到 | 说明 |
| --- | --- |
| `llamafactory-cli train` + `stage: sft` | LoRA / QLoRA 指令微调 |
| `llamafactory-cli api` | 基座模型与 LoRA 适配器的 OpenAI 兼容推理服务 |
| `data/dataset_info.json` | 数据集登记（alpaca 格式，支持上传自定义） |
| `template` 机制 | Qwen / Llama 等对话模板 |

**没有启用**：DPO / KTO / PPO / Reward Modeling、预训练、Export（合并权重）、
评测、LlamaBoard WebUI、Ray / DeepSpeed / vLLM / SGLang 后端、多模态训练。
原因是一块 24G 的 4090 跑不动，教学上也用不到。

### 版本标记

`third_party/llamafactory/.upstream` 一行记着上游版本，平台的「数据与基座」页会读它显示版本
（源码目录里的 `.git` 已删除，不能再用 `git describe`）。升级源码时记得同步改这一行。

### 升级方式

```bash
cd third_party
git clone --depth 1 --branch <tag> https://github.com/hiyouga/LLaMA-Factory llamafactory-new
# 对比后替换 data/ src/ examples/ 等目录，并同步更新本文件的版本与 commit
```

升级后要重建 `third_party/llamafactory/.venv`（`uv venv` + `uv pip install -e .`），
并用「大模型开发平台」页跑一次最小训练验证。
