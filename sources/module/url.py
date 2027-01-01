def normalize_url(url: str) -> str:
    # #comments, ?utm_... и хвостовой слэш — одна и та же ссылка
    return url.split('#')[0].split('?')[0].rstrip('/')
