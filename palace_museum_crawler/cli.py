import logging
import sys
import time
from urllib.parse import urlsplit

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options

from . import artifact_details_crawler
from .artifact_types import type_mapping
from .errors import IncompleteCrawlError
from .url_policy import (
    PalaceMuseumEgressProxy,
    navigate_to_palace_url,
    resolve_palace_url,
)


def main():
    logging.basicConfig(
        filename='error_log.txt',
        level=logging.ERROR,
        format='%(asctime)s [%(levelname)s]: %(message)s',
        encoding='utf-8',
    )

    with PalaceMuseumEgressProxy() as egress_proxy:
        chrome_options = Options()
        chrome_options.add_argument('--headless')
        chrome_options.add_argument('--log-level=3')
        egress_proxy.configure_chrome(chrome_options)

        driver = webdriver.Chrome(options=chrome_options)

        try:
            artifact_details_crawler.set_global_driver(driver)
            navigate_to_palace_url(
                driver, 'https://www.dpm.org.cn/explore/collections.html'
            )
            time.sleep(3)

            unwanted_urls = [
                'https://www.dpm.org.cn/shuziduobaoge.html',
                'https://www.dpm.org.cn/explores/courts.html',
                'https://www.dpm.org.cn/explore/protects.html',
                'https://www.dpm.org.cn/explore/cultures.html',
            ]

            div_elements = driver.find_elements(
                By.XPATH,
                '//div[contains(@class, "box")]//div[contains(@class, "div")]/a',
            )
            href_list = []
            for element in div_elements:
                href = element.get_attribute('href')
                if href and href not in unwanted_urls:
                    href_list.append(resolve_palace_url(href))

            for type_num, link in enumerate(href_list, start=1):
                current_window_handle = driver.current_window_handle
                artifact_type = urlsplit(link).path.rsplit('/', 1)[-1].split('.')[0]
                print(
                    '*' * 50
                    + f'第 {type_num} 个文物类型——{type_mapping[artifact_type]}'
                    + '*' * 50
                )
                artifact_details_crawler.main(link, type_num)
                driver.close()
                driver.switch_to.window(current_window_handle)

            print('*' * 50 + '文物已全部处理完成' + '*' * 50)
        except KeyboardInterrupt:
            logging.error('程序终止：手动中止程序\n\n' + '-' * 80 + '\n')
            print('程序终止：手动中止程序')
            sys.exit(1)
        except TimeoutError:
            logging.error('网页超时错误\n\n' + '-' * 80 + '\n')
            print('网页超时错误')
            sys.exit(1)
        except IncompleteCrawlError as error:
            logging.error('%s\n\n%s\n', error, '-' * 80)
            print(str(error))
            sys.exit(1)
        finally:
            driver.quit()


if __name__ == '__main__':
    main()
