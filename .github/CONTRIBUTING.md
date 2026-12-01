# Contributing

Bug reports and focused improvements are welcome. Before opening an issue, check for an existing report; include reproduction steps and relevant environment details, but never include credentials or private data.

For code changes, explain the behavior being changed and keep the change focused. Run the tests and verify syntax and import safety before submitting:

```bash
python -m unittest discover -s tests -v
python -m compileall -q .
python -c "import process_crawler"
```

The automated tests use local fixtures and mocks; they do not contact the Palace Museum website. Live crawling is not a suitable routine test because it can generate substantial traffic.

# 贡献指南

欢迎提交问题报告和范围明确的改进。提交问题前请先搜索已有报告；请提供复现步骤和相关环境信息，但不要提交凭据或私人数据。

代码改动请说明行为变化并保持范围聚焦。提交前运行测试并验证语法和导入安全：

```bash
python -m unittest discover -s tests -v
python -m compileall -q .
python -c "import process_crawler"
```

自动化测试使用本地样例和模拟对象，不会访问故宫博物院网站。实时爬取可能产生较多请求，不适合作为常规测试。
