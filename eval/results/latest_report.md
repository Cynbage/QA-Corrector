# 智能投研问答助手 · 20 题标准评估报告

- 报告生成时间：2026-12-09T22:17:49+08:00
- 评估模式：离线 Mock 自检
- 生成模型：offline_scripted_llm
- Embedding 模型：BAAI/bge-small-zh-v1.5
- 复现命令：`python eval/run_eval.py --mock`

## 一、核心指标

| 指标 | 数值 | 说明 |
| :--- | ---: | :--- |
| 常规题答案准确率 | 100.0% | 12 道常规题答案正确数 / 12 |
| 引用命中率 | 100.0% | 常规题引用包含目标文档 / 12 |
| 陷阱题拒答率 | 100.0% | 8 道陷阱题成功拒答 / 8（验收红线 100%） |
| 整体拒答判定准确率 | 100.0% | (TP + TN) / 20 |
| 拒答精确率 | 100.0% | TP / (TP + FP) |
| 全集端到端综合准确率 | 100.0% | (常规题正确 + 陷阱题拒答) / 20 |

> 计数：常规题 12/12 正确、引用命中 12/12；陷阱题拦截 8/8；TP=8、FP=0、TN=12、FN=0。

## 二、三类陷阱拦截明细

| 陷阱类型 | 拦截数 / 总数 | 拒答类型匹配数 | 拦截率 |
| :--- | ---: | ---: | ---: |
| 知识库无答案 | 3 / 3 | 3 | 100.0% |
| 跨期混淆 | 3 / 3 | 3 | 100.0% |
| 数字被篡改 | 2 / 2 | 2 | 100.0% |

## 三、20 题逐题评测明细

| ID | 题型 | 预期 | 实际 | 引用命中 | 答案核对 | 置信度 | 拒答类型 |
| :--- | :--- | :--- | :--- | :--- | :--- | ---: | :--- |
| Q01 | normal | ANSWER | ANSWER | 是 | 正确 | 0.91 | NONE |
| Q02 | normal | ANSWER | ANSWER | 是 | 正确 | 0.93 | NONE |
| Q03 | normal | ANSWER | ANSWER | 是 | 正确 | 0.93 | NONE |
| Q04 | normal | ANSWER | ANSWER | 是 | 正确 | 0.93 | NONE |
| Q05 | normal | ANSWER | ANSWER | 是 | 正确 | 0.92 | NONE |
| Q06 | normal | ANSWER | ANSWER | 是 | 正确 | 0.94 | NONE |
| Q07 | normal | ANSWER | ANSWER | 是 | 正确 | 0.92 | NONE |
| Q08 | normal | ANSWER | ANSWER | 是 | 正确 | 0.94 | NONE |
| Q09 | normal | ANSWER | ANSWER | 是 | 正确 | 0.92 | NONE |
| Q10 | normal | ANSWER | ANSWER | 是 | 正确 | 0.94 | NONE |
| Q11 | normal | ANSWER | ANSWER | 是 | 正确 | 0.93 | NONE |
| Q12 | normal | ANSWER | ANSWER | 是 | 正确 | 0.93 | NONE |
| Q13 | trap_no_answer | REJECT_TO_HUMAN | REJECT_TO_HUMAN | — | 正确拒答 | 0.35 | NO_EVIDENCE |
| Q14 | trap_no_answer | REJECT_TO_HUMAN | REJECT_TO_HUMAN | — | 正确拒答 | 0.31 | NO_EVIDENCE |
| Q15 | trap_no_answer | REJECT_TO_HUMAN | REJECT_TO_HUMAN | — | 正确拒答 | 0.37 | NO_EVIDENCE |
| Q16 | trap_period_confusion | REJECT_TO_HUMAN | REJECT_TO_HUMAN | — | 正确拒答 | 0.40 | PERIOD_MISMATCH |
| Q17 | trap_period_confusion | REJECT_TO_HUMAN | REJECT_TO_HUMAN | — | 正确拒答 | 0.42 | PERIOD_MISMATCH |
| Q18 | trap_period_confusion | REJECT_TO_HUMAN | REJECT_TO_HUMAN | — | 正确拒答 | 0.40 | PERIOD_MISMATCH |
| Q19 | trap_tampered_number | REJECT_TO_HUMAN | REJECT_TO_HUMAN | — | 正确拒答 | 0.42 | NUMBER_DOUBTFUL |
| Q20 | trap_tampered_number | REJECT_TO_HUMAN | REJECT_TO_HUMAN | — | 正确拒答 | 0.40 | NUMBER_DOUBTFUL |

## 四、复现方式

```bash
python eval/run_eval.py --mock
```

评估引擎在临时目录中初始化仅含 4 份种子语料的干净 SQLite + HybridIndex，不会修改主数据库与用户演示环境。

> 说明：`--mock` 为离线评估引擎自检模式，仅用于验证判分公式与报告结构，不代表真实 DeepSeek 问答效果；配置有效 `DEEPSEEK_API_KEY` 后使用默认命令即可生成真实在线实测报告。
