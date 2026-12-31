import asyncio
import os
from module.async_database import (
    get_queue, set_status, url_exist, get_channel_message_id,
    get_queue_429,
)
from module.log import log
import pycurl
from module.env import env_bot_version, env_bot_filespath, env_ch_id, env_bot_token
from aiogram import Bot
from aiogram.types import FSInputFile

# Статус 429 = Too Many Requests (ожидание повторной попытки)
STATUS_429 = 429

bot = None


async def find_video_link(filename):
    await log(f'find_video_link - {filename}')
    if not os.path.exists(filename):
        await log(f'{filename} not found', 'WARN')
        return False
    with open(filename, 'rb') as f:
        page = f.read().decode('utf-8', errors='replace')

    # New Pikabu HTML: <video class="vue-video-player player" data-source="...">
    # Old Pikabu HTML: <div class="player" data-source="...">
    # Try video tag first, then fall back to div
    import re
    m = re.search(r'<video[^>]*data-source="([^"]+)"', page)
    if m:
        return m.group(1) + '.mp4'

    ind_div = page.find('<div class="player"')
    if ind_div == -1:
        return False
    ind_attr = page.find('data-source=', ind_div)
    if ind_attr == -1:
        return False
    ind_1q = page.find('"', ind_attr) + 1
    if ind_1q == -1:
        return False
    ind_2q = page.find('"', ind_1q)
    if ind_2q == -1:
        return False
    res = page[ind_1q:ind_2q] + '.mp4'
    return res


def curl(out, link):
    with open(out, 'wb') as f:
        c = pycurl.Curl()
        c.setopt(c.URL, link)
        c.setopt(c.WRITEDATA, f)
        c.setopt(c.CAPATH, '/etc/ssl/certs')
        c.setopt(c.CAINFO, '/etc/ssl/certs/ca-certificates.crt')

        c.perform()
        code = c.getinfo(pycurl.HTTP_CODE)
        c.close()
        return code


async def process_429_item(id, link_page, from_id, ch_id):
    """Обработка одного элемента из очереди 429."""
    global bot
    if bot is None:
        bot = Bot(token=env_bot_token())

    await log(f'Повторная попытка 429: {link_page}')

    # Проверяем, загружено ли уже видео на канал
    file_id = await url_exist(link_page)
    if file_id is not None:
        msg_id = await get_channel_message_id(file_id)
        if msg_id is not None:
            await log(f'Видео уже на канале (msg_id={msg_id}), пересылаем')
            try:
                await bot.forward_message(
                    chat_id=from_id,
                    from_chat_id=ch_id,
                    message_id=msg_id,
                )
                await set_status(id, 429)  # помечаем как обработанный
                return
            except Exception as e:
                await log(f'Ошибка пересылки: {e}', 'ERROR')

    # Видео не загружено на канал — проверяем, скачано ли локально
    video_file = f'{env_bot_filespath()}/{id}.mp4'
    if os.path.exists(video_file):
        await log(f'Видео уже скачано локально ({video_file}), загружаю на канал')
        await set_status(id, 2)
    else:
        # Скачиваем заново
        await log(f'Видео не найдено, скачиваем заново')
        await set_status(id, 1)
        html_file = f'{env_bot_filespath()}/{id}.html'
        code = 0
        try:
            code = curl(html_file, link_page)
        except Exception as e:
            await log(f'Ошибка: {e}')
            await set_status(id, 11)
            return

        if code == 429:
            await log('429 Too Many Requests, ждём 10 минут', 'WARN')
            await set_status(id, STATUS_429)
            return

        await log('Поиск ссылки на видео...')
        video = await find_video_link(html_file)
        if not video:
            await set_status(id, 7)
            return

        await log('Скачиваю видео...')
        await set_status(id, 2)
        try:
            curl(video_file, video)
        except Exception as e:
            await log(f'Ошибка: {e}')
            await set_status(id, 12)
            return

    await log('Готов, скачал')
    await set_status(id, 3)


async def download():
    global bot
    if bot is None:
        bot = Bot(token=env_bot_token())
    ch_id = env_ch_id()

    rows = await get_queue()
    c = len(rows)
    if c <= 0:
        return

    await log(f'В очереди: {c}')
    for row in rows:
        await asyncio.sleep(5)
        id, link_page = row

        await log(f'Скачиваю страницу {link_page}...')
        await set_status(id, 1)
        html_file = f'{env_bot_filespath()}/{id}.html'
        code = 0
        try:
            code = curl(html_file, link_page)
        except Exception as e:
            await log(f'Ошибка {e}')
            await set_status(id, 11)
            continue

        if code == 429:
            await log(f'429 Too Many Requests, ставим в очередь 429', 'WARN')
            await set_status(id, STATUS_429)
            continue

        await log('Поиск ссылки на видео...')
        video = await find_video_link(html_file)
        if not video:
            await set_status(id, 7)
            continue

        await log('Скачиваю видео...')
        await set_status(id, 2)
        video_file = f'{env_bot_filespath()}/{id}.mp4'
        try:
            curl(video_file, video)
        except Exception as e:
            await log(f'Ошибка {e}')
            await set_status(id, 12)
            continue

        await log('Готов, скачал')
        await set_status(id, 3)


async def scheduler_429():
    """Отдельный шедулер для обработки 429 элементов, запускается раз в 10 минут."""
    global bot
    while True:
        await asyncio.sleep(600)  # 10 минут
        if bot is None:
            bot = Bot(token=env_bot_token())
        ch_id = env_ch_id()

        rows_429 = await get_queue_429()
        c = len(rows_429)
        if c <= 0:
            continue

        await log(f'Обработка очереди 429: {c} элементов')
        for row in rows_429:
            id, link_page, from_id = row
            try:
                await process_429_item(id, link_page, from_id, ch_id)
            except Exception as e:
                await log(f'Ошибка обработки 429 элемента {id}: {e}', 'ERROR')


async def scheduler():
    while True:
        await download()
        await asyncio.sleep(2)


async def main():
    async with asyncio.TaskGroup() as tg:
        tg.create_task(scheduler())
        tg.create_task(scheduler_429())


if __name__ == '__main__':
    print(f'env_bot_version {env_bot_version()}')
    FILES_PATH = env_bot_filespath()
    asyncio.run(main())
