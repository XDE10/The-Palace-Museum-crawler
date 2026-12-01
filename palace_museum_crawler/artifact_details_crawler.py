import re
import time
import logging
import os
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from .artifact_types import type_mapping
from .artifact_data_manager import extract_table_info
from .errors import ArtifactIntroError, IncompleteCrawlError
from . import csv_writer
from .url_policy import (
    ensure_current_palace_url,
    navigate_to_palace_url,
    resolve_palace_url,
)

error_messages = []  # 在全局变量中记录错误信息
global_driver = None  # 全局变量 driver
current_artifact_type = None  # 存储文物类型
artifact_total_num = 0  # 存储总文物的数量
artifact_num = 0  # 存储单个文物类型的数量
ancient_text = None  # 存储古籍分类
ancient_num = 0  # 存储古籍各分类数量


@dataclass(frozen=True)
class CrawlLimits:
    """Finite work limits applied independently to each artifact category."""

    max_pages: int = 10_000
    max_artifacts: int = 100_000
    max_requests: int = 200_000
    max_elapsed_seconds: float = 7 * 24 * 60 * 60
    max_output_bytes: int = 1024 * 1024 * 1024

    def __post_init__(self):
        for field_name in (
            'max_pages',
            'max_artifacts',
            'max_requests',
            'max_elapsed_seconds',
            'max_output_bytes',
        ):
            if getattr(self, field_name) <= 0:
                raise ValueError(f'{field_name} must be greater than zero')

    @classmethod
    def from_environment(cls):
        """Load operator-configurable limits while retaining safe defaults."""
        defaults = cls()
        return cls(
            max_pages=int(os.environ.get(
                'PALACE_CRAWLER_MAX_PAGES', defaults.max_pages
            )),
            max_artifacts=int(os.environ.get(
                'PALACE_CRAWLER_MAX_ARTIFACTS', defaults.max_artifacts
            )),
            max_requests=int(os.environ.get(
                'PALACE_CRAWLER_MAX_REQUESTS', defaults.max_requests
            )),
            max_elapsed_seconds=float(os.environ.get(
                'PALACE_CRAWLER_MAX_ELAPSED_SECONDS',
                defaults.max_elapsed_seconds,
            )),
            max_output_bytes=int(os.environ.get(
                'PALACE_CRAWLER_MAX_OUTPUT_BYTES', defaults.max_output_bytes
            )),
        )


class CrawlBudget:
    """Track page identities and resource use for one artifact category."""

    def __init__(self, limits, clock=time.monotonic):
        self.limits = limits
        self.clock = clock
        self.started_at = clock()
        self.pages = 0
        self.artifacts = 0
        self.requests = 0
        self.seen_page_identities = set()

    def check_elapsed(self):
        if self.clock() - self.started_at >= self.limits.max_elapsed_seconds:
            raise IncompleteCrawlError(
                'Incomplete crawl: elapsed time limit of '
                f'{self.limits.max_elapsed_seconds} seconds reached'
            )

    def start_page(self, page_identity):
        self.check_elapsed()
        if page_identity in self.seen_page_identities:
            raise IncompleteCrawlError(
                'Incomplete crawl: listing page identity was already processed'
            )
        if self.pages >= self.limits.max_pages:
            raise IncompleteCrawlError(
                f'Incomplete crawl: page limit of {self.limits.max_pages} reached'
            )
        self.seen_page_identities.add(page_identity)
        self.pages += 1

    def consume_artifact(self):
        self.check_elapsed()
        if self.artifacts >= self.limits.max_artifacts:
            raise IncompleteCrawlError(
                'Incomplete crawl: artifact limit of '
                f'{self.limits.max_artifacts} reached'
            )
        self.artifacts += 1

    def consume_request(self):
        self.check_elapsed()
        if self.requests >= self.limits.max_requests:
            raise IncompleteCrawlError(
                'Incomplete crawl: request limit of '
                f'{self.limits.max_requests} reached'
            )
        self.requests += 1


def process_table(parent_div, crawl_budget=None):
    if parent_div:
        tables = parent_div.find_all('div', class_='table1')
        for table in tables:
            tbody = table.find('tbody')
            if tbody:
                # 通过设置flag来跳过表头
                first_row = True
                page = extract_page_number()
                line_num = 0
                for row in tbody.find_all('tr'):
                    if first_row:  # 如果是第一行，跳过
                        first_row = False
                        continue
                    line_num += 1
                    process_artifact_row(row, page, line_num, crawl_budget)
            else:
                print("错误: 无法找到<tbody>标签")
    else:
        print("错误: 无法找到包含文物信息的父级<div>")


def process_artifact_row(row, page, line_num, crawl_budget=None):
    link = row.find("a", href=re.compile(r'/(collection|explore|ancient)/.+?/\d+'))
    if link is None:
        raise ValueError('Artifact row is missing its detail-page link')
    href = link["href"]
    intro_url = resolve_palace_url(href)
    if re.match(
        r'^/(collection|explore|ancient)/.+?/\d+', urlsplit(intro_url).path
    ) is None:
        raise ValueError(f'Unsupported artifact URL: {href}')

    if crawl_budget is not None:
        crawl_budget.consume_artifact()
        crawl_budget.consume_request()

    current_window_handle = global_driver.current_window_handle
    open_new_tab()
    try:
        navigate_to_palace_url(global_driver, intro_url)
        time.sleep(5)
        if crawl_budget is not None:
            crawl_budget.check_elapsed()
        process_artifact_details(row, page, line_num, crawl_budget)
    finally:
        global_driver.close()
        global_driver.switch_to.window(current_window_handle)


def process_artifact_details(row, page, line_num, crawl_budget=None):
    global ancient_text
    global artifact_total_num
    global artifact_num
    global ancient_num

    artifact_html = global_driver.page_source
    artifact_soup = BeautifulSoup(artifact_html, "html.parser")

    artifact_total_num += 1
    artifact_num += 1
    ancient_num += 1

    # 获取文物简介并创建文物对象
    content_edit_div = artifact_soup.find('div', class_='content_edit')
    if content_edit_div:
        info_tags = content_edit_div.find_all('p')
        info_text = extract_artifacts_info(info_tags)
        try:
            if not info_text:
                error_message = (
                    f'文物简介未找到——'
                    f'{artifact_total_num} - {type_mapping[current_artifact_type]}'
                    f'-{ancient_text + "-" if current_artifact_type == "ancients" else ""}第 {artifact_num} 件文物-'
                    f'第 {page} 页第 {line_num} 行'
                    '\n\n' + '-'*80 + '\n'
                )
                raise ArtifactIntroError(error_message)
        except ArtifactIntroError as e:
            # 在发生异常时的处理逻辑
            logging.error(f"以下文物在获取文物简介时发生异常", exc_info=True)
            print(f"以下文物在获取文物简介时发生异常:")
            info_text  = '文物简介异常'


        artifact = extract_table_info(row, current_artifact_type, info_text, artifact_total_num, artifact_num, page, line_num)

        # 把值导入古籍的分类属性
        if ancient_text:
            artifact.update_info("分类", ancient_text)

        if crawl_budget is None:
            csv_writer.append_artifact('crawled_csv', artifact)
        else:
            crawl_budget.check_elapsed()
            csv_writer.append_artifact(
                'crawled_csv',
                artifact,
                max_output_bytes=crawl_budget.limits.max_output_bytes,
            )

        if current_artifact_type != 'ancients':
            print(f'{artifact_total_num} - {type_mapping[current_artifact_type]}-第 {artifact_num} 件文物完成-' + artifact.info['文物名称'])
        else:
            print(f'{artifact_total_num} - {type_mapping[current_artifact_type]}-{ancient_text}-第 {artifact_num} 件文物完成-' + artifact.info['文物名称'])

    else:
        print("错误: 无法找到包含文物信息的<div>标签")


def extract_artifacts_info(info_tags):
    # 处理每个 <p> 标签
    for info_tag in info_tags:
        # 删除不需要的部分
        for span in info_tag.find_all("span", class_="lemma-item", style="display:none;"):
            span.decompose()

    # 连接所有非空 <p> 标签的文本内容
    info_text = ' '.join(p_tag.get_text(strip=True) for p_tag in info_tags if p_tag.get_text(strip=True))

    # 将英文逗号替换为中文逗号，删除所有空格
    info_text = info_text.replace(',', '，').replace(' ', '').replace('　', '').replace('\xa0', '')

    return info_text


def open_new_tab():
    global_driver.execute_script("window.open();")
    new_tab_handle = new_tab_handle = global_driver.window_handles[-1]
    global_driver.switch_to.window(new_tab_handle)


# 设置全局 driver 的函数
def set_global_driver(driver):
    global global_driver
    global_driver = driver


def extract_page_number():
    html_content = global_driver.page_source
    soup = BeautifulSoup(html_content, 'html.parser')

    current_page_link = soup.find('a', class_='now')
    if current_page_link is None:
        raise ValueError('Unable to find the current page number in the listing page')
    page_number = current_page_link.text
    return page_number


def extract_listing_page_identity():
    """Return a stable identity for the currently displayed listing page."""
    html_content = global_driver.page_source
    soup = BeautifulSoup(html_content, 'html.parser')
    current_page_link = soup.find('a', class_='now')
    if current_page_link is None:
        raise ValueError('Unable to find the current page number in the listing page')

    current_url = getattr(global_driver, 'current_url', '')
    url_parts = urlsplit(current_url)
    normalized_path = re.sub(r'/+', '/', url_parts.path).rstrip('/') or '/'
    category_url = urlunsplit((
        url_parts.scheme.lower(),
        url_parts.netloc.lower(),
        normalized_path,
        '',
        '',
    ))

    parent_div = soup.find('div', class_='wrap parentsHtml')
    artifact_links = ()
    if parent_div is not None:
        artifact_links = tuple(
            urljoin(current_url, link['href'])
            for link in parent_div.select('div.table1 a[href]')
            if re.search(r'/(collection|explore|ancient)/.+?/\d+', link['href'])
        )

    return (
        category_url,
        current_page_link.get_text(strip=True),
        artifact_links,
    )


def click_next_page(crawl_budget=None):
    next_page_buttons = global_driver.find_elements(By.XPATH, "//a[@class='next']")
    if not next_page_buttons:
        return False

    next_page_button = next_page_buttons[0]
    classes = next_page_button.get_attribute('class') or ''
    next_page_url = next_page_button.get_attribute('href')
    if (
        not next_page_url
        or 'disabled' in classes.split()
        or next_page_button.get_attribute('aria-disabled') == 'true'
    ):
        return False
    resolve_palace_url(next_page_url)

    previous_page_identity = extract_listing_page_identity()
    if crawl_budget is not None:
        crawl_budget.consume_request()

    wait = WebDriverWait(global_driver, 10)
    wait.until(EC.element_to_be_clickable((By.XPATH, "//a[@class='next']"))).click()
    try:
        wait.until(
            lambda _driver: _listing_page_changed(previous_page_identity)
        )
    except TimeoutException as exc:
        raise IncompleteCrawlError(
            'Incomplete crawl: next link did not change the listing page identity'
        ) from exc
    ensure_current_palace_url(global_driver)
    time.sleep(5)
    if crawl_budget is not None:
        crawl_budget.check_elapsed()
    return True


def _listing_page_changed(previous_page_identity):
    try:
        return extract_listing_page_identity() != previous_page_identity
    except ValueError:
        return False


def jump_to_page(page):
    # 找到搜索框元素
    search_box = global_driver.find_element(By.ID, "text_se")

    # 在搜索框中输入查询内容
    search_box.clear()
    search_box.send_keys(page)

    # 找到跳转按钮元素
    jump_button = global_driver.find_element(By.ID, "btn_new")

    # 点击跳转按钮
    jump_button.click()

    # 等待页面加载
    time.sleep(5)
    ensure_current_palace_url(global_driver)


def process_ancient_link(link, crawl_budget):
    global ancient_text

    approved_link = resolve_palace_url(link)
    ancient_text = text_content_list[link_elements.index(link)]
    current_window_handle = global_driver.current_window_handle

    open_new_tab()
    try:
        crawl_budget.consume_request()
        navigate_to_palace_url(global_driver, approved_link)
        time.sleep(5)
        crawl_budget.check_elapsed()

        while True:
            list_html = global_driver.page_source
            list_soup = BeautifulSoup(list_html, "html.parser")
            parent_div = list_soup.find('div', class_='wrap parentsHtml')
            page = extract_page_number()
            crawl_budget.start_page(extract_listing_page_identity())
            print('*' * 50 + f'第 25 个文物类型——古籍-{ancient_text}-第 {page} 页' + '*' * 50)
            process_table(parent_div, crawl_budget)
            print('*' * 50 + f'第 25 个文物类型——古籍-{ancient_text}-第 {page} 页已完成' + '*' * 50 + '\n')
            if not click_next_page(crawl_budget):
                break
    finally:
        global_driver.close()
        global_driver.switch_to.window(current_window_handle)


def main(url, artifact_type_number, limits=None):
    global current_artifact_type
    global artifact_num
    global ancient_num
    global error_messages
    global ancient_text

    error_messages = []
    ancient_text = None

    approved_url = resolve_palace_url(url)
    match_artifact = re.fullmatch(
        r'/(?:collection|explore)/([^/]+)\.html', urlsplit(approved_url).path
    )
    if match_artifact is None:
        raise ValueError(f'Unsupported collection URL: {url}')
    current_artifact_type = match_artifact.group(1)
    if current_artifact_type not in type_mapping:
        raise ValueError(f'Unsupported artifact category: {current_artifact_type}')

    crawl_budget = CrawlBudget(limits or CrawlLimits.from_environment())
    open_new_tab()

    crawl_budget.consume_request()
    navigate_to_palace_url(global_driver, approved_url)

    time.sleep(5)
    crawl_budget.check_elapsed()

    if current_artifact_type != 'ancients':
        while True:
            html = global_driver.page_source
            soup = BeautifulSoup(html, "html.parser")

            page = extract_page_number()
            crawl_budget.start_page(extract_listing_page_identity())
            print('*'*50 + f'第 {artifact_type_number} 个文物类型——{type_mapping[current_artifact_type]}-第 {page} 页' + '*'*50 )
            parent_div = soup.find('div', class_='wrap parentsHtml')
            process_table(parent_div, crawl_budget)

            print('*'*50 + f'第 {artifact_type_number} 个文物类型——{type_mapping[current_artifact_type]}-第 {page} 页已完成' + '*'*50 + '\n')
            if not click_next_page(crawl_budget):
                print(f'第 {artifact_type_number} 个文物类型——{type_mapping[current_artifact_type]}已全部完成——总数 {artifact_num}')
                break
    else:
        # 查找 'text' div 元素
        text_div = global_driver.find_element(By.CLASS_NAME, 'text')

        # 提取链接文本内容并放入列表
        global text_content_list, link_elements
        links = text_div.find_elements(By.TAG_NAME, 'a')
        text_content_list = [link.text for link in links]

        link_elements = [
            resolve_palace_url(link.get_attribute('href'))
            for link in text_div.find_elements(By.TAG_NAME, 'a')
        ]

        ancient_page = 0
        for link in link_elements:
            process_ancient_link(link, crawl_budget)
            print(f'古籍-第 {ancient_page+1} 个分类-{text_content_list[ancient_page]}-已完成——总数 {ancient_num}' + '\n')
            ancient_num = 0
            ancient_page += 1
        print(f'第 {artifact_type_number} 个文物类型——{type_mapping[current_artifact_type]}已全部完成——总数 {artifact_num}' + '\n')

    artifact_num = 0
