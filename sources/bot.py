import asyncio
import os
import logging
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram import F
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramNetworkError, TelegramRetryAfter
from aiogram.types import FSInputFile
from module.async_database import get_file_id, get_one_in_process, get_queue_len, set_status, url_exist, add_link_to_queue, get_channel_message_id, delete_from_files, db_info, is_link_deleted, delete_from_process, is_link_in_queue
from module.log import log
from module.messages import POST_DELETED_TEXT, POST_TOO_BIG_TEXT, POST_UPLOAD_ERROR_TEXT, POST_ALREADY_QUEUED_TEXT
from module.url import normalize_url
from module.env import env_ch_id, env_bot_token, env_bot_version, env_bot_filespath
import cv2
from random import random

logging.basicConfig(level=logging.INFO)


session = AiohttpSession(timeout=60)
bot = Bot(env_bot_token(), session=session)
dp = Dispatcher()
CH_ID = env_ch_id()
FILES_PATH = env_bot_filespath()


async def retry_telegram_call(coro_func, *args, max_retries=3, **kwargs):
    """Retry Telegram API call on network errors and flood control."""
    attempt = 0
    while True:
        try:
            return await coro_func(*args, **kwargs)
        except TelegramRetryAfter as e:
            await log(f'Flood control, ждём {e.retry_after}с', 'WARN')
            await asyncio.sleep(e.retry_after)
        except TelegramNetworkError as e:
            attempt += 1
            if attempt >= max_retries:
                await log(f'Telegram API failed after {max_retries} retries: {e}', 'ERROR')
                raise
            wait_time = 5 * attempt
            await log(f'Telegram API timeout, retry {attempt}/{max_retries} in {wait_time}s', 'WARN')
            await asyncio.sleep(wait_time)


def delete_files(id):
    fn_html = f'{FILES_PATH}/{id}.html'
    fn_mp4 = f'{FILES_PATH}/{id}.mp4'
    if os.path.exists(fn_html):
        os.remove(fn_html)
    if os.path.exists(fn_mp4):
        os.remove(fn_mp4)


async def notify_user(from_id, message_id, text):
    try:
        # Уведомление best-effort: не тормозим конвейер долгими таймаутами
        await retry_telegram_call(
            bot.edit_message_text,
            chat_id=from_id,
            message_id=message_id,
            text=text,
            request_timeout=20
        )
    except Exception as e:
        await log(f'Не удалось уведомить {from_id}: {e}', 'WARN')


@dp.message(Command('start'))
async def cmd_start(message: types.Message):
    # answer вместо reply: пользователь может удалить своё сообщение до ответа бота
    await retry_telegram_call(message.answer, f'Пришли ТОЛЬКО ссылку на пост Пикабу с видео\nОчередь: {await get_queue_len()}')


@dp.message(Command('info'))
async def cmd_info(message: types.Message):
    await retry_telegram_call(
        message.answer,
        f'''version: {env_bot_version()}\n
        {await db_info()}\n
        '''
    )


@dp.message(F.text)
async def any_text(message: types.Message):
    if message.entities is None:
        return
    # Ссылка может быть не первой сущностью (например, перед ней жирный текст)
    url_entity = next((e for e in message.entities if e.type == 'url'), None)
    if url_entity is None:
        return
    url = url_entity.extract_from(message.text)

    if not url.startswith('https://pikabu.ru/story/'):
        await retry_telegram_call(message.answer, 'Это ссылка не на пост Пикабу, а что-то ещё...')
        return

    # Отрезаем #fragment, ?query и хвостовой слэш — иначе одна ссылка считается разными
    url = normalize_url(url)

    if await is_link_deleted(url):
        await retry_telegram_call(message.answer, POST_DELETED_TEXT)
        return

    if await is_link_in_queue(url):
        await retry_telegram_call(message.answer, POST_ALREADY_QUEUED_TEXT)
        return

    bot_message = await retry_telegram_call(message.answer, 'Работаем...')

    from_id = message.from_user.id

    file_id = await url_exist(url)
    if file_id is None:
        await add_link_to_queue(url, from_id, bot_message.message_id)
        await retry_telegram_call(bot_message.edit_text, f'Добавлено в очередь\nВ очереди {await get_queue_len()}, придётся немного подождать')
    else:
        await retry_telegram_call(bot_message.delete)
        await send_from_channel(file_id, from_id)
            


async def send_from_channel(file_id, from_id):
    message_id = await get_channel_message_id(file_id)
    if message_id is None:
        await log(f'files id={file_id} исчез из БД, пересылка невозможна', 'WARN')
        return
    try:
        await retry_telegram_call(
            bot.forward_message,
            chat_id=from_id,
            from_chat_id=CH_ID,
            message_id=message_id
        )
    except TelegramBadRequest as e:
        if 'MESSAGE_ID_INVALID' in str(e) or 'message to forward not found' in str(e):
            # Видео не найдено на канале — удалить из кэша и поставить в очередь заново
            bot_message = await retry_telegram_call(bot.send_message, from_id, 'oops, i did it again')
            url = await delete_from_files(file_id)
            if url is not None:
                await add_link_to_queue(url, from_id, bot_message.message_id)
            


async def update_status():
    row = await get_one_in_process()
    if row is None:
        return

    process_id, link_page, status_id, from_id, message_id = row

    await log(f'В работе: {process_id}, статус {status_id}...')
    user_gone = False
    try:
        await retry_telegram_call(
            bot.edit_message_text,
            text=f'{link_page}\nСтатус: {status_id}\nОчередь: {await get_queue_len()}\n{random()}',
            chat_id=from_id,
            message_id=message_id
        )
    except (TelegramBadRequest, TelegramAPIError) as e:
        msg = str(e)
        print(msg)
        if 'message to edit not found' in msg:
            await set_status(process_id, 13)
            user_gone = True
        elif 'deactivated' in msg:
            await log(f'User {from_id} deactivated, skipping process {process_id}', 'WARN')
            await set_status(process_id, 13)
            user_gone = True

    # Статус 4 тоже обрабатываем: если бот упал посреди загрузки, строка не должна висеть вечно
    if status_id in (3, 4):
        await set_status(process_id, 4)

        # Пока скачивали/ждали, эту ссылку мог загрузить другой элемент — не плодим дубликаты на канале
        existing_file_id = await url_exist(link_page)
        if existing_file_id is not None:
            await log(f'{link_page} уже на канале, пересылаем без повторной загрузки')
            delete_files(process_id)
            await delete_from_process(process_id)
            if not user_gone:
                await send_from_channel(existing_file_id, from_id)
            return

        filename = f'{FILES_PATH}/{process_id}.mp4'
        if not os.path.exists(filename):
            await log(f'{filename} не найден', 'WARN')
            await set_status(process_id, 7)
            await notify_user(from_id, message_id, POST_UPLOAD_ERROR_TEXT)
            return
        filesize = os.stat(filename).st_size / (1024 * 1024)
        if filesize >= 50:
            await set_status(process_id, 5)
            delete_files(process_id)
            await notify_user(from_id, message_id, POST_TOO_BIG_TEXT)
            return
        await log(f'Загружаю на канал {filename}')
        cv2video = cv2.VideoCapture(filename)
        height = cv2video.get(cv2.CAP_PROP_FRAME_HEIGHT)
        width  = cv2video.get(cv2.CAP_PROP_FRAME_WIDTH)
        fps = cv2video.get(cv2.CAP_PROP_FPS)
        frame_count = cv2video.get(cv2.CAP_PROP_FRAME_COUNT)
        cv2video.release()
        duration = int(frame_count / fps) if fps > 0 and frame_count > 0 else None
        ch_message = None
        try:
            bot_me = await retry_telegram_call(bot.get_me)
            ch_message = await retry_telegram_call(
                bot.send_video,
                chat_id=CH_ID,
                video=FSInputFile(path=filename),
                caption=f'{link_page}\n@{bot_me.username}',
                height=height,
                width=width,
                duration=duration,
                request_timeout=300
            )
        except Exception as e:
            await set_status(process_id, 10)
            await log(e, 'ERROR on uploading')
            await notify_user(from_id, message_id, POST_UPLOAD_ERROR_TEXT)
        delete_files(process_id)

        if ch_message is None:
            await log(f'{process_id} не был загружен в канал')
            return

        ch_id = ch_message.message_id
        await log(f'Загрузил {ch_id}')
        file_id = await get_file_id(ch_id, link_page, process_id)
        if user_gone:
            return
        # Удаление не должно блокировать пересылку видео пользователю
        try:
            await retry_telegram_call(bot.delete_message, chat_id=from_id, message_id=message_id)
        except (TelegramAPIError, TelegramBadRequest) as e:
            await log(f'Не удалось удалить сообщение {message_id}: {e}', 'WARN')
        try:
            await send_from_channel(file_id, from_id)
        except TelegramNetworkError as e:
            await log(f'Пересылка не удалась, повтор через 5с: {e}', 'WARN')
            await asyncio.sleep(5)
            await send_from_channel(file_id, from_id)


async def scheduler():
    while True:
        try:
            await update_status()
        except TelegramNetworkError as e:
            await log(f'Telegram API timeout, retrying in 5s: {e}', 'WARN')
            await asyncio.sleep(5)
        except Exception as e:
            await log(e, 'ERROR (scheduler)')
        await asyncio.sleep(2)


async def start_bot():
    # bot.me() внутри start_polling не защищён ретраями aiogram:
    # при таймауте на старте весь процесс падает — перезапускаем polling сами
    while True:
        try:
            await dp.start_polling(bot)
            return
        except TelegramNetworkError as e:
            await log(f'Polling упал на сетевой ошибке, перезапуск через 10с: {e}', 'WARN')
            await asyncio.sleep(10)


async def main():
    async with asyncio.TaskGroup() as tg:
        tg.create_task(start_bot())
        tg.create_task(scheduler())


if __name__ == "__main__":
    print(f'env_bot_version {env_bot_version()}')
    asyncio.run(main())
