import csv
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup

from palace_museum_crawler import artifact_data_manager, artifact_details_crawler, csv_writer
from palace_museum_crawler import cli as crawler_cli
from palace_museum_crawler.artifact_types import class_mapping, type_mapping
from palace_museum_crawler.errors import IncompleteCrawlError


class CsvWriterTests(unittest.TestCase):
    def test_appends_rows_and_writes_header_once(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            first = class_mapping['ceramics']()
            first.update_info('文物名称', '器物一')
            second = class_mapping['ceramics']()
            second.update_info('文物名称', '器物二')

            output_path = csv_writer.append_artifact(temp_dir, first)
            csv_writer.append_artifact(temp_dir, second)

            with output_path.open(newline='', encoding='utf-8') as output_file:
                rows = list(csv.reader(output_file))

        self.assertEqual(rows[0], list(class_mapping['ceramics']().info))
        self.assertEqual([row[0] for row in rows[1:]], ['器物一', '器物二'])

    def test_rejects_artifacts_without_a_category(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(ValueError, 'Unsupported artifact type'):
                csv_writer.append_artifact(temp_dir, object())

    def test_output_limit_rejects_row_without_growing_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            first = class_mapping['ceramics']()
            first.update_info('文物名称', '器物一')
            output_path = csv_writer.append_artifact(temp_dir, first)
            original_output = output_path.read_bytes()

            second = class_mapping['ceramics']()
            second.update_info('文物名称', '器物二')
            with self.assertRaisesRegex(IncompleteCrawlError, 'output byte limit'):
                csv_writer.append_artifact(
                    temp_dir,
                    second,
                    max_output_bytes=len(original_output),
                )

            self.assertEqual(output_path.read_bytes(), original_output)


class ArtifactProcessingTests(unittest.TestCase):
    @staticmethod
    def limits(**overrides):
        values = {
            'max_pages': 10,
            'max_artifacts': 10,
            'max_requests': 10,
            'max_elapsed_seconds': 10,
            'max_output_bytes': 10_000,
        }
        values.update(overrides)
        return artifact_details_crawler.CrawlLimits(**values)

    def test_detail_row_is_parsed_and_written_to_csv(self):
        row = BeautifulSoup(
            '<tr><td>器物</td><td>清</td><td>分类</td><td>窑口</td>'
            '<td><img src="/Uploads/Picture/test.jpg"></td></tr>',
            'html.parser',
        ).tr
        driver = type('Driver', (), {
            'page_source': '<div class="content_edit"><p>测试简介</p></div>'
        })()
        old_driver = artifact_details_crawler.global_driver
        old_counts = (
            artifact_details_crawler.artifact_total_num,
            artifact_details_crawler.artifact_num,
            artifact_details_crawler.ancient_num,
        )
        artifact_details_crawler.set_global_driver(driver)
        artifact_details_crawler.current_artifact_type = 'ceramics'
        artifact_details_crawler.ancient_text = None
        artifact_details_crawler.artifact_total_num = 0
        artifact_details_crawler.artifact_num = 0
        artifact_details_crawler.ancient_num = 0
        append_artifact = csv_writer.append_artifact

        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                with patch.object(
                    artifact_details_crawler.csv_writer,
                    'append_artifact',
                    side_effect=lambda folder, item: append_artifact(
                        Path(temp_dir) / folder, item
                    ),
                ):
                    artifact_details_crawler.process_artifact_details(row, 1, 1)

                output_path = Path(temp_dir) / 'crawled_csv' / 'ceramics.csv'
                with output_path.open(newline='', encoding='utf-8') as output_file:
                    rows = list(csv.reader(output_file))

            self.assertEqual(rows[1][0:2], ['器物', '清'])
            self.assertEqual(
                rows[1][2], 'https://www.dpm.org.cn/Uploads/Picture/test.jpg'
            )
            self.assertEqual(rows[1][-1], '测试简介')
        finally:
            artifact_details_crawler.set_global_driver(old_driver)
            (
                artifact_details_crawler.artifact_total_num,
                artifact_details_crawler.artifact_num,
                artifact_details_crawler.ancient_num,
            ) = old_counts

    def test_absolute_image_urls_are_preserved(self):
        row = BeautifulSoup(
            '<tr><td>器物</td><td>明</td><td>分类</td><td>窑口</td>'
            '<td><img src="https://images.example/item.jpg"></td></tr>',
            'html.parser',
        ).tr

        artifact = artifact_data_manager.extract_table_info(
            row, 'ceramics', '简介', 1, 1, 1, 1
        )

        self.assertEqual(artifact.info['图片链接'], 'https://images.example/item.jpg')

    def test_category_mappings_are_complete_and_consistent(self):
        self.assertEqual(set(class_mapping), set(type_mapping))

    def test_missing_page_number_is_reported(self):
        old_driver = artifact_details_crawler.global_driver
        artifact_details_crawler.set_global_driver(
            type('Driver', (), {'page_source': '<html></html>'})()
        )
        try:
            with self.assertRaisesRegex(ValueError, 'current page number'):
                artifact_details_crawler.extract_page_number()
        finally:
            artifact_details_crawler.set_global_driver(old_driver)

    def test_next_page_returns_false_when_no_next_link_exists(self):
        old_driver = artifact_details_crawler.global_driver
        artifact_details_crawler.set_global_driver(
            type('Driver', (), {'find_elements': lambda *_args: []})()
        )
        try:
            self.assertFalse(artifact_details_crawler.click_next_page())
        finally:
            artifact_details_crawler.set_global_driver(old_driver)

    def test_listing_cycle_is_rejected_before_reprocessing(self):
        budget = artifact_details_crawler.CrawlBudget(
            self.limits(), clock=lambda: 0
        )
        first_page = ('https://example.test/ceramics', '1', ('artifact-1',))
        second_page = ('https://example.test/ceramics', '2', ('artifact-2',))

        budget.start_page(first_page)
        budget.start_page(second_page)
        with self.assertRaisesRegex(IncompleteCrawlError, 'already processed'):
            budget.start_page(first_page)

        self.assertEqual(budget.pages, 2)

    def test_non_progressing_next_link_is_rejected(self):
        page_source = (
            '<a class="now">1</a><div class="wrap parentsHtml">'
            '<div class="table1"><a href="/collection/ceramics/1">item</a>'
            '</div></div>'
        )
        next_button = Mock()
        next_button.get_attribute.side_effect = lambda attribute: {
            'aria-disabled': 'false',
            'class': 'next',
            'href': 'https://example.test/ceramics?page=1',
        }.get(attribute)
        driver = type('Driver', (), {
            'current_url': 'https://example.test/ceramics?page=1',
            'find_elements': lambda *_args: [next_button],
            'page_source': page_source,
        })()
        wait = Mock()
        wait.until.side_effect = [next_button, artifact_details_crawler.TimeoutException()]
        budget = artifact_details_crawler.CrawlBudget(
            self.limits(), clock=lambda: 0
        )
        old_driver = artifact_details_crawler.global_driver
        artifact_details_crawler.set_global_driver(driver)

        try:
            with (
                patch(
                    'palace_museum_crawler.artifact_details_crawler.WebDriverWait',
                    return_value=wait,
                ),
                self.assertRaisesRegex(IncompleteCrawlError, 'did not change'),
            ):
                artifact_details_crawler.click_next_page(budget)

            self.assertEqual(budget.requests, 1)
            next_button.click.assert_called_once_with()
        finally:
            artifact_details_crawler.set_global_driver(old_driver)

    def test_distinct_listing_pages_remain_allowed(self):
        budget = artifact_details_crawler.CrawlBudget(
            self.limits(), clock=lambda: 0
        )

        budget.start_page(('https://example.test/ceramics', '1', ('artifact-1',)))
        budget.start_page(('https://example.test/ceramics', '2', ('artifact-2',)))

        self.assertEqual(budget.pages, 2)

    def test_work_limits_stop_before_excess_work(self):
        limits = self.limits(max_pages=1, max_artifacts=1, max_requests=1)

        page_budget = artifact_details_crawler.CrawlBudget(limits, clock=lambda: 0)
        page_budget.start_page(('category', '1', ('artifact-1',)))
        with self.assertRaisesRegex(IncompleteCrawlError, 'page limit'):
            page_budget.start_page(('category', '2', ('artifact-2',)))

        artifact_budget = artifact_details_crawler.CrawlBudget(
            limits, clock=lambda: 0
        )
        artifact_budget.consume_artifact()
        with self.assertRaisesRegex(IncompleteCrawlError, 'artifact limit'):
            artifact_budget.consume_artifact()

        request_budget = artifact_details_crawler.CrawlBudget(
            limits, clock=lambda: 0
        )
        request_budget.consume_request()
        with self.assertRaisesRegex(IncompleteCrawlError, 'request limit'):
            request_budget.consume_request()

    def test_elapsed_limit_stops_further_work(self):
        clock_values = iter((0, 11))
        budget = artifact_details_crawler.CrawlBudget(
            self.limits(max_elapsed_seconds=10),
            clock=lambda: next(clock_values),
        )

        with self.assertRaisesRegex(IncompleteCrawlError, 'elapsed time limit'):
            budget.consume_request()

    def test_detail_tab_is_closed_when_page_load_fails(self):
        class FakeSwitchTo:
            def __init__(self, driver):
                self.driver = driver

            def window(self, handle):
                self.driver.current_window_handle = handle

        class FakeDriver:
            def __init__(self):
                self.current_window_handle = 'listing'
                self.window_handles = ['listing']
                self.switch_to = FakeSwitchTo(self)
                self.close_count = 0

            def execute_script(self, _script):
                self.window_handles.append('detail')

            def get(self, _url):
                raise RuntimeError('simulated detail-page failure')

            def close(self):
                self.close_count += 1
                self.window_handles.pop()

        driver = FakeDriver()
        old_driver = artifact_details_crawler.global_driver
        artifact_details_crawler.set_global_driver(driver)
        row = BeautifulSoup(
            '<tr><td><a href="/collection/ceramics/123">详情</a></td></tr>',
            'html.parser',
        ).tr
        try:
            with (
                patch('palace_museum_crawler.artifact_details_crawler.time.sleep'),
                self.assertRaisesRegex(RuntimeError, 'simulated detail-page failure'),
            ):
                artifact_details_crawler.process_artifact_row(row, 1, 1)

            self.assertEqual(driver.current_window_handle, 'listing')
            self.assertEqual(driver.close_count, 1)
            self.assertEqual(driver.window_handles, ['listing'])
        finally:
            artifact_details_crawler.set_global_driver(old_driver)


class EntryPointTests(unittest.TestCase):
    def test_import_does_not_start_browser_or_create_runtime_files(self):
        project_root = Path(__file__).resolve().parents[1]
        environment = os.environ.copy()
        environment['PYTHONPATH'] = str(project_root)

        with tempfile.TemporaryDirectory() as temp_dir:
            subprocess.run(
                [
                    sys.executable,
                    '-c',
                    'import palace_museum_crawler; import process_crawler',
                ],
                cwd=temp_dir,
                env=environment,
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertEqual(list(Path(temp_dir).iterdir()), [])

    def test_browser_is_closed_when_startup_fails(self):
        class FakeDriver:
            quit_called = False

            def get(self, _url):
                raise RuntimeError('simulated startup failure')

            def quit(self):
                self.quit_called = True

        driver = FakeDriver()
        with (
            patch('palace_museum_crawler.cli.logging.basicConfig'),
            patch('palace_museum_crawler.cli.webdriver.Chrome', return_value=driver),
            patch(
                'palace_museum_crawler.cli.artifact_details_crawler.set_global_driver'
            ),
            patch('palace_museum_crawler.cli.time.sleep'),
            self.assertRaisesRegex(RuntimeError, 'simulated startup failure'),
        ):
            crawler_cli.main()

        self.assertTrue(driver.quit_called)


if __name__ == '__main__':
    unittest.main()
