"""
Парсер ссылок на видео с Pikabu.ru.

Поддерживает два режима:
1. BS4 — для страниц с серверным рендерингом (статичный HTML)
2. Playwright — для SPA-страниц (видео рендерится на клиенте)

Приоритет: Playwright > BS4
"""

from bs4 import BeautifulSoup
from typing import Optional


def find_video_links_bs4(html_filename: str) -> list[dict]:
    """
    Извлекает ссылки на видео из HTML-файла через BeautifulSoup.

    Поддерживает несколько форматов:
    - <div class="player" data-source="..."> (старая вёрстка)
    - <video src="..."> (прямой video-тег)
    - JSON в <script type="application/json"> (embedded данные)

    Returns:
        Список словарей с полями: source, story_id, duration, size
    """
    results = []

    with open(html_filename, 'r', encoding='utf-8') as f:
        html = f.read()

    soup = BeautifulSoup(html, 'lxml')

    # 1. Ищем <div class="player" data-source="...">
    players = soup.find_all(
        'div',
        class_=lambda x: x and 'player' in x,
        attrs={'data-source': True}
    )
    for player in players:
        results.append({
            'source': player.get('data-source'),
            'story_id': player.get('data-story-id'),
            'duration': player.get('data-duration'),
            'size': player.get('data-mp4-size'),
        })

    # 2. Ищем <video src="...">
    if not results:
        videos = soup.find_all('video', attrs={'src': True})
        for video in videos:
            results.append({
                'source': video.get('src'),
                'story_id': None,
                'duration': None,
                'size': None,
            })

    # 3. Ищем JSON embedded в <script type="application/json">
    if not results:
        for script in soup.find_all('script', type='application/json'):
            try:
                data = script.decode_contents()
                import json
                parsed = json.loads(data)
                # Ищем videoUrl или similar поля
                for key in ('videoUrl', 'video_url', 'src', 'source'):
                    if isinstance(parsed, dict) and key in parsed:
                        val = parsed[key]
                        if isinstance(val, str) and val.endswith('.mp4'):
                            results.append({
                                'source': val,
                                'story_id': None,
                                'duration': None,
                                'size': None,
                            })
                        elif isinstance(val, list):
                            for item in val:
                                if isinstance(item, str) and item.endswith('.mp4'):
                                    results.append({
                                        'source': item,
                                        'story_id': None,
                                        'duration': None,
                                        'size': None,
                                    })
            except (json.JSONDecodeError, AttributeError):
                continue

    # 4. Ищем .mp4 ссылки через regex (крайний случай)
    if not results:
        import re
        mp4_links = re.findall(
            r'https?://[^\s"\'<>]+\.mp4[^\s"\'<>]*',
            html
        )
        for link in mp4_links:
            # Убираем trailing символы
            link = link.rstrip('>"\')')
            results.append({
                'source': link,
                'story_id': None,
                'duration': None,
                'size': None,
            })

    # Фильтруем: оставляем только валидные URL
    valid = []
    for item in results:
        source = item.get('source')
        if source and source.startswith('http') and ('.mp4' in source or 'video' in source.lower()):
            valid.append(item)

    return valid


def find_video_link(html_filename: str) -> Optional[str]:
    """
    Извлекает первую найденную ссылку на видео.

    Returns:
        URL видео или None, если не найдено.
    """
    links = find_video_links_bs4(html_filename)
    if links:
        return links[0].get('source')
    return None
