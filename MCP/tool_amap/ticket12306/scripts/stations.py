#!/usr/bin/env python3
"""Fetch and cache 12306 station data (Python port of stations.mjs)."""

import json
import os
import re
import sys
import time
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_FILE = os.path.join(BASE_DIR, '..', 'data', 'stations.json')
CACHE_TTL = 7 * 24 * 3600 * 1000  # ms

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
}


# --- Internal helpers ---

def _fetch_text(url, headers, timeout=30):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read().decode('utf-8', errors='replace')


def _now_ms():
    return int(time.time() * 1000)


def fetch_station_script():
    home_html = _fetch_text('https://www.12306.cn/index/', HEADERS)

    m = re.search(r'station_name\.js\?station_version=([\d.]+)', home_html)
    if m:
        js_url = f'https://www.12306.cn/index/script/station_name.js?station_version={m.group(1)}'
    else:
        js_url = 'https://kyfw.12306.cn/otn/resources/js/framework/station_name.js'

    return _fetch_text(js_url, HEADERS)


def parse_station_data(js_text):
    # Format: @bjb|北京北|VAP|beijingbei|bjb|0|0357|北京|||
    #          [0]  [1]   [2]   [3]     [4] [5] [6] [7] [8][9][10]
    m = re.search(r"'([^']+)'", js_text)
    raw = m.group(1) if m else ''
    entries = [e for e in raw.split('@') if e]

    stations = {}
    city_stations = {}
    name_stations = {}
    city_codes = {}

    for entry in entries:
        parts = entry.split('|')
        name = parts[1] if len(parts) > 1 else ''
        code = parts[2] if len(parts) > 2 else ''
        pinyin = parts[3] if len(parts) > 3 else ''
        short_py = parts[4] if len(parts) > 4 else ''
        city = (parts[7] if len(parts) > 7 and parts[7] else '') or name  # field [7] = city name from 12306
        if not name or not code:
            continue

        stations[code] = {
            'station_name': name,
            'station_code': code,
            'station_pinyin': pinyin,
            'station_short': short_py,
            'city': city,
        }
        name_stations[name] = {'station_code': code, 'station_name': name}
        city_stations.setdefault(city, []).append({'station_code': code, 'station_name': name})
        if name == city:
            city_codes[city] = {'station_code': code, 'station_name': name}

    return {
        'STATIONS': stations,
        'CITY_STATIONS': city_stations,
        'NAME_STATIONS': name_stations,
        'CITY_CODES': city_codes,
    }


# --- Core functions ---

def load_stations(force_refresh=False):
    """Return station data dict, using the 7-day local cache when possible."""
    if not force_refresh and os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, encoding='utf-8') as f:
                cached = json.load(f)
            if _now_ms() - cached.get('ts', 0) < CACHE_TTL:
                return cached['data']
        except (ValueError, KeyError, OSError):
            pass  # corrupt cache -> refetch

    print('Fetching station data from 12306...', file=sys.stderr)
    raw = fetch_station_script()
    data = parse_station_data(raw)

    os.makedirs(os.path.dirname(os.path.abspath(CACHE_FILE)), exist_ok=True)
    with open(CACHE_FILE, 'w', encoding='utf-8') as f:
        json.dump({'ts': _now_ms(), 'data': data}, f, ensure_ascii=False)
    print(f"Cached {len(data['STATIONS'])} stations", file=sys.stderr)

    return data


def resolve_station(data, name):
    """Resolve a station name / city name / pinyin to {station_code, station_name}."""
    if name in data['NAME_STATIONS']:
        return data['NAME_STATIONS'][name]
    if name in data['CITY_CODES']:
        return data['CITY_CODES'][name]
    if name in data['CITY_STATIONS']:
        return data['CITY_STATIONS'][name][0]

    trimmed = re.sub(r'[市站]$', '', name)
    if trimmed in data['CITY_CODES']:
        return data['CITY_CODES'][trimmed]
    if trimmed in data['CITY_STATIONS']:
        return data['CITY_STATIONS'][trimmed][0]
    return None


# --- CLI ---

def _main():
    if len(sys.argv) < 2:
        print('Usage: stations.py <station name>', file=sys.stderr)
        sys.exit(1)

    data = load_stations()
    name = sys.argv[1]
    result = resolve_station(data, name)
    if result is None:
        print(f'Station not found: {name}', file=sys.stderr)
        sys.exit(1)

    print(json.dumps(result, ensure_ascii=False))
    city = data['STATIONS'].get(result['station_code'], {}).get('city') or name
    if city in data['CITY_STATIONS']:
        print(f'\nAll stations in {city}:')
        for s in data['CITY_STATIONS'][city]:
            print(f"  {s['station_name']} ({s['station_code']})")


if __name__ == '__main__':
    _main()
