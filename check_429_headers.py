#!/usr/bin/env python3
import pycurl, os

FILES_PATH = os.environ.get('FILES_PATH', '/files')
url = 'https://pikabu.ru/story/surovyiy_vrach_14660562'
out = f'{FILES_PATH}/check_429.html'

c = pycurl.Curl()
c.setopt(c.URL, url)
c.setopt(c.WRITEDATA, open(out, 'wb'))
c.setopt(c.CAPATH, '/etc/ssl/certs')
c.setopt(c.CAINFO, '/etc/ssl/certs/ca-certificates.crt')
c.setopt(c.VERBOSE, True)
c.perform()
code = c.getinfo(pycurl.HTTP_CODE)
c.close()

print(f'HTTP code: {code}')
