#!/usr/bin/env python3
import pycurl, os, re

FILES_PATH = os.environ.get('FILES_PATH', '/files')
url = 'https://pikabu.ru/story/surovyiy_vrach_14660562'
out = f'{FILES_PATH}/test_page3.html'

c = pycurl.Curl()
c.setopt(c.URL, url)
c.setopt(c.WRITEDATA, open(out, 'wb'))
c.setopt(c.CAPATH, '/etc/ssl/certs')
c.setopt(c.CAINFO, '/etc/ssl/certs/ca-certificates.crt')
c.perform()
c.close()

with open(out, 'rb') as f:
    page = f.read().decode('utf-8', errors='replace')

print(f'Page size: {len(page)}')
print()

# Check for player div
ind_div = page.find('<div class="player"')
print(f'div.player found: {ind_div != -1}')

# Check for data-source
ind_attr = page.find('data-source=')
print(f'data-source found: {ind_attr != -1}')

# Check for video-related classes
video_divs = re.findall(r'<div[^>]*class="[^"]*video[^"]*"[^>]*>', page)
print(f'video divs: {len(video_divs)}')
for v in video_divs[:3]:
    print(f'  {v[:300]}')

# Check for player divs with any attributes
player_divs = re.findall(r'<div[^>]*player[^>]*>', page)
print(f'player divs: {len(player_divs)}')
for p in player_divs[:5]:
    print(f'  {p[:300]}')

# Check for data-source attribute values
sources = re.findall(r'data-source="([^"]+)"', page)
print(f'data-source values: {len(sources)}')
for s in sources[:3]:
    print(f'  {s[:200]}')

# Check for video src
video_srcs = re.findall(r'src="([^"]*video[^"]*|[^"]*mp4[^"]*)"', page, re.IGNORECASE)
print(f'video srcs: {len(video_srcs)}')
for v in video_srcs[:5]:
    print(f'  {v[:200]}')

# Check for data-src
data_srcs = re.findall(r'data-src="([^"]+)"', page)
print(f'data-src values: {len(data_srcs)}')
for s in data_srcs[:5]:
    print(f'  {s[:200]}')

# Check for pikabu CDN or media URLs
cdn_urls = re.findall(r'(pikabu\.cdn\.[^"\\s]+|cdn\.pikabu\.[^"\\s]+)', page)
print(f'CDN URLs: {len(cdn_urls)}')
for c_url in cdn_urls[:5]:
    print(f'  {c_url[:200]}')

# Also look at the HTML around "player" keyword
idx = page.lower().find('player')
if idx >= 0:
    print(f'\n=== Context around "player" (pos {idx}) ===')
    print(page[max(0,idx-100):idx+500])

# Look for story-player or story__player
story_player = re.findall(r'class="[^"]*story[-_]?player[^"]*"', page)
print(f'\nstory-player classes: {len(story_player)}')
for s in story_player[:5]:
    print(f'  {s}')

# Look for media or embed
media_divs = re.findall(r'<div[^>]*class="[^"]*media[^"]*"[^>]*>', page, re.IGNORECASE)
print(f'media divs: {len(media_divs)}')
for m in media_divs[:3]:
    print(f'  {m[:300]}')

# Look for iframe
iframes = re.findall(r'<iframe[^>]*src="([^"]*)"', page)
print(f'iframes: {len(iframes)}')
for i in iframes[:5]:
    print(f'  {i[:200]}')

# Look for video file in script tags
script_tags = re.findall(r'<script[^>]*>(.*?)</script>', page, re.DOTALL)
print(f'\nScript tags: {len(script_tags)}')
for i, s in enumerate(script_tags[:5]):
    if 'video' in s.lower() or 'mp4' in s.lower() or 'pikabu' in s.lower():
        print(f'  Script {i} has video/mp4/pikabu content')
        # Find relevant lines
        for line in s.split('\n')[:10]:
            if 'video' in line.lower() or 'mp4' in line.lower() or 'source' in line.lower():
                print(f'    {line.strip()[:200]}')
