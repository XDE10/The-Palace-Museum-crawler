# 故宫博物院藏品爬虫

[简体中文](#故宫博物院藏品爬虫) · [English](#the-palace-museum-collection-crawler)

从故宫博物院藏品目录采集藏品名称、年代、详情页简介和图片链接，并按类别保存为 CSV。项目使用 Selenium 驱动浏览器访问公开网页；采集结果取决于网站当时提供的页面内容。

## 使用

需要 Python 3.10 或更高版本、可用的 Google Chrome 浏览器和互联网连接。Selenium Manager 首次运行时可能需要下载匹配的浏览器驱动。

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Windows PowerShell 可将安装命令替换为：

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

启动完整在线采集：

```bash
.venv/bin/python -m palace_museum_crawler
```

Windows 使用 `.\.venv\Scripts\python.exe -m palace_museum_crawler`。原有的 `process_crawler.py` 启动方式仍兼容。采集命令会遍历网站目录中的类别和分页，运行时间及请求量由网站内容决定；请先遵守故宫博物院网站条款，避免不必要或高频请求。新采集的 CSV 写入仓库根目录下的 `crawled_csv/`，不会覆盖随仓库提供的旧数据快照。

每个文物类别都独立限制分页数、文物数、请求数、运行时间和输出文件大小。可通过 `PALACE_CRAWLER_MAX_PAGES`、`PALACE_CRAWLER_MAX_ARTIFACTS`、`PALACE_CRAWLER_MAX_REQUESTS`、`PALACE_CRAWLER_MAX_ELAPSED_SECONDS` 和 `PALACE_CRAWLER_MAX_OUTPUT_BYTES` 调整限制。达到限制或网站分页重复时，程序会明确报告采集未完成并停止，避免重复请求和 CSV 持续增长。

## 数据与限制

仓库中的 `output_csv/` 是已有的历史 CSV 快照，不是本轮重新采集或完整性验收的结果。快照未记录可靠的采集日期，部分文件缺失或含有与表头列数不一致的历史行；请勿将其视为完整目录或当前官方统计。新采集结果也未经独立校验。

网页内容及图片归其各自权利人所有。仓库没有声明数据集或代码的开放许可证；使用、复制或再分发前，请自行确认故宫博物院网站条款及相关权利许可。爬虫不下载图片文件，只保存来源页面给出的图片链接。

## 开发

导入入口不会启动浏览器或访问网络。运行测试和语法检查：

```bash
python -m compileall -q palace_museum_crawler process_crawler.py tests
python -c "import palace_museum_crawler; import process_crawler"
python -m unittest discover -s tests -v
```

更多信息见 [贡献指南](.github/CONTRIBUTING.md)、[行为准则](.github/CODE_OF_CONDUCT.md) 和 [安全政策](.github/SECURITY.md)。

# The Palace Museum Collection Crawler

[简体中文](#故宫博物院藏品爬虫) · [English](#the-palace-museum-collection-crawler)

This Selenium-based crawler collects artifact names, periods, detail-page descriptions, and image links from the Palace Museum's public collection catalogue, saving results as category-specific CSV files. Results depend on the pages available at crawl time.

## Usage

Requires Python 3.10 or later, an available Google Chrome browser, and an internet connection. Selenium Manager may download a matching browser driver on first run.

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

On Windows PowerShell, use:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Run the full online crawl:

```bash
.venv/bin/python -m palace_museum_crawler
```

On Windows, run `.\.venv\Scripts\python.exe -m palace_museum_crawler`. The original `process_crawler.py` command remains compatible. The command traverses the catalogue categories and pages; runtime and request volume depend on the site's content. Follow the Palace Museum website's terms and avoid unnecessary or high-frequency requests. New CSV files are written to `crawled_csv/` at the repository root; the existing snapshot is not overwritten.

Each artifact category has independent limits for pages, artifacts, requests, elapsed time, and output-file bytes. Configure them with `PALACE_CRAWLER_MAX_PAGES`, `PALACE_CRAWLER_MAX_ARTIFACTS`, `PALACE_CRAWLER_MAX_REQUESTS`, `PALACE_CRAWLER_MAX_ELAPSED_SECONDS`, and `PALACE_CRAWLER_MAX_OUTPUT_BYTES`. Reaching a limit or encountering repeated pagination reports an incomplete crawl and stops further work, preventing repeated requests and unbounded CSV growth.

## Data and limitations

The committed `output_csv/` files are historical snapshots, not a fresh crawl or a verified complete dataset. They have no reliable collection date, and some files are missing or contain historical rows whose column counts do not match the header. Do not treat them as a complete catalogue or current official statistics. Newly crawled output is not independently verified either.

Web content and images belong to their respective rights holders. This repository does not declare an open license for its code or dataset. Confirm the Palace Museum website's terms and applicable rights before using, copying, or redistributing material. The crawler does not download image files; it records image links supplied by source pages.

## Development

Importing the entry point does not launch a browser or access the network. Run tests and syntax checks with:

```bash
python -m compileall -q palace_museum_crawler process_crawler.py tests
python -c "import palace_museum_crawler; import process_crawler"
python -m unittest discover -s tests -v
```

See the [contribution guide](.github/CONTRIBUTING.md), [code of conduct](.github/CODE_OF_CONDUCT.md), and [security policy](.github/SECURITY.md).
