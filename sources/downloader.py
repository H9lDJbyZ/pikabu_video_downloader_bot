import asyncio
import os
import re
import time
from module.async_database import (
    get_queue_one, set_status, url_exist, get_channel_message_id,
    get_queue_429, delete_from_process, reset_stuck,
)
from module.log import log
from module.messages import POST_DELETED_TEXT, POST_429_DELAY_TEXT, POST_NO_VIDEO_TEXT, POST_DOWNLOAD_ERROR_TEXT
from module.url import normalize_url
import pycurl
from module.env import env_bot_version, env_bot_filespath, env_ch_id, env_bot_token
from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramNetworkError, TelegramRetryAfter

USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'

# Статус 429 = Too Many Requests (ожидание повторной попытки)
STATUS_429 = 429
RETRY_COOLDOWN = 600  # повторная попытка 429 не раньше чем через 10 минут

session = AiohttpSession(timeout=60)
bot = None
# id -> время, раньше которого элемент не повторяем
retry_not_before = {}


def ensure_bot():
    global bot
    if bot is None:
        bot = Bot(token=env_bot_token(), session=session)
    return bot


async def find_video_link(filename, link_page):
    await log(f'find_video_link - {filename}')
    if not os.path.exists(filename):
        await log(f'{filename} not found', 'WARN')
        return False
    with open(filename, 'rb') as f:
        page = f.read().decode('utf-8', errors='replace')

    # Ищем видео только в основном посте: <article data-story-id="ID из URL">.
    # Ниже на странице есть предложенные посты с видео — их скачивать нельзя.
    link_page = normalize_url(link_page)
    m_id = re.search(r'_(\d+)/?$', link_page)
    if not m_id:
        await log(f'Не удалось извлечь story id из {link_page}', 'WARN')
        return False
    story_id = m_id.group(1)
    m_article = re.search(rf'<article[^>]*data-story-id="{story_id}"[^>]*>', page)
    if not m_article:
        await log(f'Основной пост {story_id} не найден на странице (удалён или без видео)')
        return False
    end = page.find('</article>', m_article.end())
    story_html = page[m_article.end():end if end != -1 else len(page)]

    # New Pikabu HTML: <video class="vue-video-player player" data-source="...">
    # Old Pikabu HTML: <div class="player" data-source="...">
    m = re.search(r'<video[^>]*data-source="([^"]+)"', story_html)
    if m:
        return m.group(1) + '.mp4'

    ind_div = story_html.find('<div class="player"')
    if ind_div == -1:
        return False
    ind_attr = story_html.find('data-source=', ind_div)
    if ind_attr == -1:
        return False
    ind_1q = story_html.find('"', ind_attr) + 1
    if ind_1q == -1:
        return False
    ind_2q = story_html.find('"', ind_1q)
    if ind_2q == -1:
        return False
    res = story_html[ind_1q:ind_2q] + '.mp4'
    return res


def curl(out, link, timeout=120):
    with open(out, 'wb') as f:
        c = pycurl.Curl()
        c.setopt(c.URL, link)
        c.setopt(c.WRITEDATA, f)
        c.setopt(c.CAPATH, '/etc/ssl/certs')
        c.setopt(c.CAINFO, '/etc/ssl/certs/ca-certificates.crt')
        c.setopt(c.CONNECTTIMEOUT, 15)
        c.setopt(c.TIMEOUT, timeout)
        c.setopt(c.FOLLOWLOCATION, 1)
        c.setopt(c.MAXREDIRS, 5)
        c.setopt(c.USERAGENT, USER_AGENT)

        c.perform()
        code = c.getinfo(pycurl.HTTP_CODE)
        c.close()
        return code


def remove_file(path):
    if os.path.exists(path):
        os.remove(path)


async def notify_user(from_id, message_id, text):
    ensure_bot()
    attempt = 0
    while True:
        try:
            # Уведомление best-effort: не тормозим конвейер долгими таймаутами
            await bot.edit_message_text(
                chat_id=from_id,
                message_id=message_id,
                text=text,
                request_timeout=20
            )
            return
        except TelegramRetryAfter as e:
            await log(f'Flood control, ждём {e.retry_after}с', 'WARN')
            await asyncio.sleep(e.retry_after)
        except TelegramNetworkError as e:
            attempt += 1
            if attempt >= 2:
                await log(f'Не удалось уведомить {from_id}: {e}', 'WARN')
                return
            await log(f'Уведомление {from_id}: таймаут, повтор через 5с', 'WARN')
            await asyncio.sleep(5)
        except Exception as e:
            await log(f'Не удалось уведомить {from_id}: {e}', 'WARN')
            return


async def process_item(id, link_page, from_id, message_id, ch_id, is_retry=False):
    """Единая обработка одного элемента. Возвращает итоговый статус (None — строка закрыта)."""
    ensure_bot()
    link_page = normalize_url(link_page)
    files_path = env_bot_filespath()
    video_file = f'{files_path}/{id}.mp4'
    html_file = f'{files_path}/{id}.html'

    # Видео уже на канале — пересылаем и закрываем строку очереди
    file_id = await url_exist(link_page)
    if file_id is not None:
        msg_id = await get_channel_message_id(file_id)
        if msg_id is not None:
            await log(f'Видео уже на канале (msg_id={msg_id}), пересылаем')
            attempt = 0
            while True:
                try:
                    await bot.forward_message(
                        chat_id=from_id,
                        from_chat_id=ch_id,
                        message_id=msg_id,
                    )
                    break
                except TelegramRetryAfter as e:
                    await log(f'Flood control, ждём {e.retry_after}с', 'WARN')
                    await asyncio.sleep(e.retry_after)
                except TelegramNetworkError as e:
                    attempt += 1
                    if attempt >= 2:
                        await log(f'Ошибка пересылки: {e}', 'ERROR')
                        break
                    await log(f'Пересылка: таймаут, повтор через 5с', 'WARN')
                    await asyncio.sleep(5)
                except Exception as e:
                    await log(f'Ошибка пересылки: {e}', 'ERROR')
                    break
            # Видео уже на канале — скачивать заново нельзя (дубликат на канале).
            # Если переслать не удалось, пользователь получит видео, отправив ссылку снова.
            await delete_from_process(id)
            return None

    if os.path.exists(video_file):
        # Видео уже скачано локально — бот загрузит его на канал
        await log(f'Видео уже скачано локально ({video_file})')
        await set_status(id, 3)
        return 3

    await asyncio.sleep(10)  # 10 секунд между запросами к Пикабу
    await log(f'Скачиваю страницу {link_page}...')
    await set_status(id, 1)
    try:
        code = await asyncio.to_thread(curl, html_file, link_page, 60)
    except Exception as e:
        await log(f'Ошибка {e}')
        await set_status(id, 11)
        remove_file(html_file)
        await notify_user(from_id, message_id, POST_DOWNLOAD_ERROR_TEXT)
        return 11

    if code == 429:
        await log('429 Too Many Requests, ставим в очередь 429', 'WARN')
        await set_status(id, STATUS_429)
        remove_file(html_file)
        # Уведомляем только при первом 429, при повторах не спамим
        if not is_retry:
            await notify_user(from_id, message_id, POST_429_DELAY_TEXT)
        return STATUS_429

    if code == 404:
        await log(f'Страница {link_page} не найдена (404), пост удалён')
        await set_status(id, 404)
        remove_file(html_file)
        await notify_user(from_id, message_id, POST_DELETED_TEXT)
        return 404

    await log('Поиск ссылки на видео...')
    video = await find_video_link(html_file, link_page)
    remove_file(html_file)
    if not video:
        await set_status(id, 7)
        await notify_user(from_id, message_id, POST_NO_VIDEO_TEXT)
        return 7

    await log('Скачиваю видео...')
    await set_status(id, 2)
    try:
        code = await asyncio.to_thread(curl, video_file, video, 600)
    except Exception as e:
        await log(f'Ошибка {e}')
        await set_status(id, 12)
        remove_file(video_file)
        await notify_user(from_id, message_id, POST_DOWNLOAD_ERROR_TEXT)
        return 12

    if code == 429:
        await log('429 от CDN при скачивании видео, ставим в очередь 429', 'WARN')
        await set_status(id, STATUS_429)
        remove_file(video_file)
        return STATUS_429

    if code != 200 or not os.path.exists(video_file) or os.path.getsize(video_file) == 0:
        await log(f'Видео не скачано: HTTP {code}', 'ERROR')
        await set_status(id, 12)
        remove_file(video_file)
        await notify_user(from_id, message_id, POST_DOWNLOAD_ERROR_TEXT)
        return 12

    await log('Готов, скачал')
    await set_status(id, 3)
    return 3


async def download():
    """Один вызов — один элемент: сначала очередь 0, если пуста — очередь 429."""
    ch_id = env_ch_id()
    now = time.monotonic()

    row = await get_queue_one()
    is_retry = False
    if row is None:
        # Новые ссылки важнее: 429 повторяем только когда очередь 0 пуста,
        # и не чаще раза в 10 минут на элемент
        for r in await get_queue_429():
            if retry_not_before.get(r[0], 0) <= now:
                row = r
                is_retry = True
                break
    if row is None:
        return

    id, link_page, from_id, message_id = row
    if is_retry:
        await log(f'Повторная попытка 429: {link_page}')
    result = await process_item(id, link_page, from_id, message_id, ch_id, is_retry=is_retry)
    if result == STATUS_429:
        retry_not_before[id] = time.monotonic() + RETRY_COOLDOWN
    else:
        retry_not_before.pop(id, None)


async def scheduler():
    while True:
        try:
            await download()
        except Exception as e:
            await log(e, 'ERROR (downloader scheduler)')
        await asyncio.sleep(2)


async def main():
    recovered = await reset_stuck()
    if recovered:
        await log(f'Восстановлено после сбоя: {recovered} строк (статусы 1/2 -> 0)')
    # После рестарта кулдауны потеряны — не выпускаем 429-элементы к Пикабу сразу
    now = time.monotonic()
    for r in await get_queue_429():
        retry_not_before[r[0]] = now + RETRY_COOLDOWN
    await scheduler()


if __name__ == '__main__':
    print(f'env_bot_version {env_bot_version()}')
    asyncio.run(main())
