"""
Спаider для извлечения ссылок на видео с Pikabu.ru.

Использует Playwright для рендеринга SPA-страниц.
Перехватывает network-запросы для поиска API с video URL,
ищет embedded JSON в DOM, fallback — клик по кнопке "Скачать видео".
"""

import asyncio
import re
from typing import Optional, Set

try:
    from playwright.async_api import async_playwright, Page, Response
    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False


# Паттерн CDN-ссылок Pikabu
# Пример: https://cs3.pikabu.ru/s/2026/12/25/22/5ib2j5el_s0f0d9m0_512x624_slp.mp4
CDN_PATTERN = re.compile(
    r'https?://cs\d+\.pikabu\.ru/s/\d{4}/\d{2}/\d{2}/\d+/[^\s"\'<>]+\.mp4[^\s"\'<>]*'
)


async def _extract_video_from_response(response: Response) -> Optional[str]:
    """Извлекает video URL из HTTP-ответа."""
    try:
        content_type = response.headers.get('content-type', '')
        status = response.status

        # Ищем JSON-ответы с video URL
        if status == 200 and ('json' in content_type or 'text' in content_type):
            text = await response.text()

            # 1. Прямая CDN-ссылка
            match = CDN_PATTERN.search(text)
            if match:
                return match.group(0)

            # 2. JSON с videoUrl/video_url/src
            import json
            try:
                data = json.loads(text)
                url = _find_video_url_in_json(data)
                if url:
                    return url
            except (json.JSONDecodeError, TypeError):
                pass

    except Exception:
        pass
    return None


def _find_video_url_in_json(data, depth: int = 0) -> Optional[str]:
    """Рекурсивно ищет video URL в JSON-структуре."""
    if depth > 10:
        return None

    if isinstance(data, str):
        match = CDN_PATTERN.search(data)
        if match:
            return match.group(0)
        if data.endswith('.mp4'):
            return data
        return None

    if isinstance(data, dict):
        # Проверяем ключи, связанные с видео
        for key in ('videoUrl', 'video_url', 'videoSrc', 'video_src',
                     'src', 'source', 'url', 'file', 'path'):
            if key in data:
                val = data[key]
                if isinstance(val, str):
                    match = CDN_PATTERN.search(val)
                    if match:
                        return match.group(0)
                    if val.endswith('.mp4'):
                        return val
                elif isinstance(val, dict):
                    result = _find_video_url_in_json(val, depth + 1)
                    if result:
                        return result

        # Рекурсивный поиск по всем значениям
        for val in data.values():
            result = _find_video_url_in_json(val, depth + 1)
            if result:
                return result

    if isinstance(data, list):
        for item in data:
            result = _find_video_url_in_json(item, depth + 1)
            if result:
                return result

    return None


async def find_video_link_playwright(url: str, timeout: int = 30000) -> Optional[str]:
    """
    Извлекает ссылку на видео через Playwright.

    Алгоритм:
    1. Перехватывает network-запросы, ищет CDN-ссылки и JSON с video URL
    2. Ищет embedded JSON в DOM
    3. Fallback — клик по кнопке "Скачать видео"
    """
    if not PLAYWRIGHT_AVAILABLE:
        return None

    found_urls: Set[str] = set()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent=(
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/120.0.0.0 Safari/537.36'
            ),
            viewport={'width': 1920, 'height': 1080},
        )
        page = await context.new_page()

        # Перехватываем responses для поиска video URL
        async def on_response(response: Response):
            video_url = await _extract_video_from_response(response)
            if video_url:
                found_urls.add(video_url)

        page.on('response', on_response)

        try:
            await page.goto(url, wait_until='domcontentloaded', timeout=timeout)

            # Ждём рендеринга SPA
            await page.wait_for_timeout(5000)

            # Ищем embedded JSON в DOM
            embedded_jsons = await page.evaluate('''() => {
                const results = [];
                document.querySelectorAll('script[type="application/json"]').forEach(s => {
                    try {
                        results.push(s.textContent);
                    } catch(e) {}
                });
                return results;
            }''')

            for json_text in embedded_jsons:
                try:
                    import json
                    data = json.loads(json_text)
                    video_url = _find_video_url_in_json(data)
                    if video_url:
                        found_urls.add(video_url)
                except (json.JSONDecodeError, TypeError):
                    continue

            # Ищем embedded JSON в window.__INITIAL_STATE__ и similar
            js_results = await page.evaluate('''() => {
                const keys = ['__INITIAL_STATE__', '__NEXT_DATA__', 'window.PkbData', 'window.__NUXT__'];
                const results = [];
                for (const key of keys) {
                    try {
                        const parts = key.split('.');
                        let obj = window;
                        for (const part of parts) {
                            if (obj && obj[part] !== undefined) {
                                obj = obj[part];
                            } else {
                                obj = null;
                                break;
                            }
                        }
                        if (obj && typeof obj === 'object') {
                            results.push(JSON.stringify(obj));
                        }
                    } catch(e) {}
                }
                return results;
            }''')

            for json_str in js_results:
                try:
                    import json
                    data = json.loads(json_str)
                    video_url = _find_video_url_in_json(data)
                    if video_url:
                        found_urls.add(video_url)
                except (json.JSONDecodeError, TypeError):
                    continue

            # Fallback: ищем кнопку "Скачать видео" и кликаем
            if not found_urls:
                video_url = await _click_download_button(page, url)
                if video_url:
                    found_urls.add(video_url)

            # Fallback: ищем video элементы в DOM
            if not found_urls:
                video_url = await _find_video_in_dom(page)
                if video_url:
                    found_urls.add(video_url)

        except Exception as e:
            pass
        finally:
            await context.close()
            await browser.close()

        if found_urls:
            return next(iter(found_urls))

        return None


async def _click_download_button(page: Page, base_url: str) -> Optional[str]:
    """
    Ищет и кликает кнопку "Скачать видео", перехватывая ответ.
    """
    found_urls: Set[str] = set()

    async def on_response(response: Response):
        video_url = await _extract_video_from_response(response)
        if video_url:
            found_urls.add(video_url)

    page.on('response', on_response)

    try:
        # Ищем кнопки с текстом "Скачать", "Download", "video"
        selectors = [
            'button:has-text("Скачать")',
            'button:has-text("download")',
            'a:has-text("Скачать")',
            'a:has-text("download")',
            '[data-action*="download"]',
            '.player__download',
            '.video-download',
            '.download-video',
        ]

        for selector in selectors:
            try:
                elements = await page.query_selector_all(selector)
                for el in elements:
                    text = await el.inner_text()
                    if 'скачать' in text.lower() or 'download' in text.lower():
                        await el.click()
                        await page.wait_for_timeout(3000)
                        if found_urls:
                            return next(iter(found_urls))
            except Exception:
                continue

    except Exception:
        pass

    return None


async def _find_video_in_dom(page: Page) -> Optional[str]:
    """Ищет video элементы в DOM после рендеринга."""
    try:
        # Ищем <video src="...">
        video_src = await page.evaluate('''() => {
            const video = document.querySelector('video[src]');
            return video ? video.src : null;
        }''')
        if video_src and ('.mp4' in video_src or 'pikabu' in video_src.lower()):
            return video_src

        # Ищем <source src="..."> внутри video
        source_src = await page.evaluate('''() => {
            const source = document.querySelector('video source[src]');
            return source ? source.src : null;
        }''')
        if source_src and ('.mp4' in source_src or 'pikabu' in source_src.lower()):
            return source_src

        # Ищем data-source в плеере
        player_source = await page.evaluate('''() => {
            const player = document.querySelector('[data-source]');
            return player ? player.dataset.source : null;
        }''')
        if player_source:
            return player_source

    except Exception:
        pass

    return None


async def find_video_link(url: str, timeout: int = 30000) -> Optional[str]:
    """
    Основной метод для извлечения видео-ссылки.
    """
    return await find_video_link_playwright(url, timeout)
