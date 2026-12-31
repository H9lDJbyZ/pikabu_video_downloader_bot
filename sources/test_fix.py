#!/usr/bin/env python3
import os, re

FILES_PATH = os.environ.get('FILES_PATH', '/files')
filename = f'{FILES_PATH}/test_page3.html'

def find_video_link(filename):
    if not os.path.exists(filename):
        print(f'{filename} not found')
        return False
    with open(filename, 'rb') as f:
        page = f.read().decode('utf-8', errors='replace')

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

result = find_video_link(filename)
print(f'Result: {result}')
