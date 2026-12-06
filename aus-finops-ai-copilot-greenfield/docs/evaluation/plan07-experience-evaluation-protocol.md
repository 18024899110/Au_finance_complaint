# Plan 07 历史经验评测协议

本协议只定义评测证据的生成方式，不批准模型、阈值、租户配置或 Milvus Alias。所有报告
必须带有 Plan 01 实验协议哈希，并将 `activation_eligible` 固定为 `false`。

## 数据与隐私

- 开发阶段只使用合成数据；真实或已批准汇总数据必须带有独立治理引用。
- Gold Set 只包含结构化分类码、版本引用和不可逆指纹，不保存原始 Case、客户文本、
  原始附件、消息、完整 Draft 或临时假名映射。
- 调参、锁定留出、硬安全、容量和业务 UAT 必须按 source group 隔离；同一个来源组不能
  跨分区出现。
- 读取锁定留出集前必须存在独立的候选批准引用；报告不能批准自己。

## 评测维度

报告至少覆盖：直接标识符检测召回率/误报率、准标识符泛化后的残余泄漏、重新识别攻击
硬门禁、语义差异保留、检索召回/精度、差异覆盖、正确无答案、租户隔离、错误版本/哈希
候选拒绝、延迟和容量观察。

任何硬安全失败、跨租户候选、原始内容泄漏、重新识别风险或错误无答案都不能用平均指标
抵消。实验结果只进入版本化报告，不能自动写入启用配置。

## 运行方式

`packages/evaluation/experience` 的 runner 仅接受结构化输入，使用受控 Candidate adapter
和 detached signer。生成报告后使用：

```powershell
.\.venv\Scripts\python.exe scripts/validate_experience_evaluation_report.py --report <report.json>
```

未获得隐私、风险、业务和受控启用审批前，不得用报告创建或启用租户经验配置。
