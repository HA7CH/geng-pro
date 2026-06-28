# 用 Ralph Loop 驱动 geng-pro 批量筛查

Ralph Loop 每轮做一件事：从队列取下一篇没处理过的论文 → 拉它的补充材料 →
跑检测电池组 → 写单篇结果 → 刷新 dashboard，直到队列清空。
检测核心是**幂等、逐篇可续跑**的，所以中断后再起会自动跳过已完成的。

## 一、准备队列 (paper-centric，不含人)

`~/.geng/queue.jsonl`，每行一篇论文：

```json
{"id":"paper-0001","title":"...","doi":"10.1038/...","url":"https://doi.org/10.1038/...","file":"/abs/path/to/SI.xlsx"}
```

- `id` 唯一即可（建议用 DOI 压平）；`file` 指向已下载的补充材料 xlsx/csv。
- 还没下载补充材料的，把 `file` 留空，Ralph 那轮负责去下（见下）。

## 二、Ralph Loop 每轮指令（建议）

> 「读 `~/.geng/queue.jsonl`，运行 `python3 -m geng_pro queue-next`。
> 如果它返回 `status: all-done`，运行 `python3 -m geng_pro dashboard` 后停止 loop。
> 如果某篇 `file` 缺失，按其 `doi` 从 OpenAlex/Europe PMC 找**开放获取**的补充材料表格
> 下载到 `~/.geng/si/<id>.xlsx`，回填 `file` 字段后再 `queue-next`。
> 每处理 5 篇刷新一次 `python3 -m geng_pro dashboard`。」

`queue-next` 的输出是结构化 JSON（`status/id/band/score/remaining`），Ralph 可直接据此决策。

**论文级评分**：若每篇论文有多个补充数据文件，用 `python3 -m geng_pro paper-scan <该论文SI目录> --json` 把它们聚成**一篇论文一个可疑度分数**（`paper_band` + `paper_score_0_100`），这才是 skill 的头号产出。

## 三、伦理护栏（Ralph 必须遵守，硬性）

1. **只出预警不下结论**——任何产物不得出现"造假/不端"等定性词。
2. **只扫开放获取(OA)补充材料**，尊重速率限制，不绕付费墙、不爬非公开数据。
3. **不建公开名单、不按人排名**——dashboard 与所有产物只以**论文**为单位。
4. **人在回路**——Ralph 止于"生成 dashboard / 单篇报告"，不自动对外发送、不自动举报。
5. **数据质量诚实**——解析置信度低的结果自动降级，提示重新提取。

## 四、定时版（可选）

也可挂成定时任务（`schedule` skill / cron）按周低频跑同样的 `queue-next` 循环。
