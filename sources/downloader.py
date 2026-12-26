import asyncio
import os
import time
from typing import Optional

from module.async_database import get_queue, set_status
from module.log import log
from module.env import env_bot_version, env_bot_filespath

# Пытаемся импортировать spider (Playwright)
try:
    from module.pikabu_spider import find_video_link as find_video_link_spider, PLAYWRIGHT_AVAILABLE
except ImportError:
    PLAYWRIGHT_AVAILABLE = False

# BS4 парсер (для не-SPA страниц)
from module.find_video import find_video_link as find_video_link_bs4

FILES_PATH = env_bot_filespath()

# Настройки retry
MAX_RETRIES = 3
RETRY_DELAY = 5  # секунды
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB лимит


def curl_with_retry(out: str, link: str, max_retries: int = MAX_RETRIES) -> bool:
    """
    Скачивает файл с retry-логикой и лимитом размера.

    Args:
        out: Путь сохранения.
        link: URL для скачивания.
        max_retries: Максимум попыток.

    Returns:
        True при успехе, False при ошибке.
    """
    import pycurl

    for attempt in range(1, max_retries + 1):
        try:
            with open(out, 'wb') as f:
                c = pycurl.Curl()
                c.setopt(c.URL, link)
                c.setopt(c.WRITEDATA, f)
                c.setopt(c.CAPATH, '/etc/ssl/certs')
                c.setopt(c.CAINFO, '/etc/ssl/certs/ca-certificates.crt')
                # Лимит размера файла (50MB)
                c.setopt(c.MAXFILESIZE, MAX_FILE_SIZE)
                # Таймауты
                c.setopt(c.CONNECTTIMEOUT, 30)
                c.setopt(c.TIMEOUT, 300)

                c.perform()
                c.close()
            return True

        except pycurl.error as e:
            log(f'pycurl error (attempt {attempt}/{max_retries}): {e}', 'WARN')
            if attempt < max_retries:
                time.sleep(RETRY_DELAY * attempt)  # экспоненциальная задержка
            else:
                return False

        except Exception as e:
            log(f'Unexpected error downloading {link}: {e}', 'ERROR')
            return False

    return False


async def find_video_link(html_file: str, page_url: str) -> Optional[str]:
    """
    Ищет ссылку на видео в HTML-файле.

    Приоритет:
    1. Playwright spider (SPA — перехват network-запросов + embedded JSON)
    2. BS4 parser (статичный HTML)

    Args:
        html_file: Путь к HTML-файлу.
        page_url: Оригинальная ссылка на пост Pikabu.

    Returns:
        URL видео или None.
    """
    # 1. Пробуем Playwright spider (SPA)
    if PLAYWRIGHT_AVAILABLE:
        try:
            video_url = await find_video_link_spider(page_url)
            if video_url:
                await log(f'Video found via Playwright: {video_url}')
                return video_url
        except Exception as e:
            await log(f'Playwright spider failed: {e}', 'WARN')

    # 2. Fallback на BS4 parser
    try:
        video_url = find_video_link_bs4(html_file)
        if video_url:
            await log(f'Video found via BS4: {video_url}')
            return video_url
    except Exception as e:
        await log(f'BS4 parser failed: {e}', 'WARN')

    await log('Video link not found', 'WARN')
    return None


async def download():
    """
    Обрабатывает очередь задач: скачивает страницу, ищет видео, скачивает видео.
    """
    rows = await get_queue()
    count = len(rows) if rows else 0

    if count <= 0:
        return

    await log(f'In queue: {count}')

    for row in rows:
        await asyncio.sleep(2)
        task_id, link_page = row

        await log(f'Downloading page {link_page}...')
        await set_status(task_id, 1)

        html_file = f'{FILES_PATH}/{task_id}.html'
        try:
            if not curl_with_retry(html_file, link_page):
                await log(f'Failed to download page: {link_page}', 'ERROR')
                await set_status(task_id, 11)
                continue
        except Exception as e:
            await log(f'Page download error: {e}', 'ERROR')
            await set_status(task_id, 11)
            continue

        await log('Searching for video link...')
        video_url = await find_video_link(html_file, link_page)

        if not video_url:
            await set_status(task_id, 7)
            continue

        await log(f'Video URL: {video_url}')
        await log('Downloading video...')
        await set_status(task_id, 2)

        video_file = f'{FILES_PATH}/{task_id}.mp4'
        try:
            if not curl_with_retry(video_file, video_url):
                await log(f'Failed to download video: {video_url}', 'ERROR')
                await set_status(task_id, 12)
                continue
        except Exception as e:
            await log(f'Video download error: {e}', 'ERROR')
            await set_status(task_id, 12)
            continue

        await log(f'Done: {task_id}')
        await set_status(task_id, 3)


async def scheduler():
    """
    Планировщик: периодически проверяет очередь задач.
    """
    while True:
        try:
            await download()
        except Exception as e:
            await log(f'Scheduler error: {e}', 'ERROR')

        await asyncio.sleep(2)


if __name__ == '__main__':
    print(f'env_bot_version {env_bot_version()}')
    asyncio.run(scheduler())
