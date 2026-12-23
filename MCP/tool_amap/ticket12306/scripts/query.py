#!/usr/bin/env python3
"""Query 12306 train tickets: schedule, remaining tickets, prices
(Python port of query.mjs)."""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from stations import load_stations, resolve_station

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_TZ_CN = timezone(timedelta(hours=8))  # Asia/Shanghai, no DST

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
    'Referer': 'https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc',
}

# 12306 API returns pipe-delimited fields; index mapping:
# ref: https://blog.csdn.net/a460550542/article/details/86302597
F = {
    'trainNo': 2, 'trainCode': 3, 'fromCode': 6, 'toCode': 7,
    'departTime': 8, 'arriveTime': 9, 'duration': 10, 'canBuy': 11, 'date': 13,
    'gr': 21, 'rw': 23, 'rz': 24, 'tz': 25, 'wz': 26, 'yw': 28, 'yz': 29,
    'ze': 30, 'zy': 31, 'swz': 32, 'dw': 33,
}


# --- Argument parsing ---

def _die(msg, code=1):
    print(msg, file=sys.stderr)
    sys.exit(code)


# Options that consume a value; used to glue values that start with "-" (e.g. --arrive -18:00)
_VALUE_OPTS = {
    '-d', '--date', '-t', '--type', '--depart', '--arrive', '--max-duration',
    '--seat', '-f', '--format', '-o', '--output',
}


def _normalize_argv(argv):
    out = []
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok in _VALUE_OPTS and i + 1 < len(argv) and argv[i + 1].startswith('-'):
            out.append(f'{tok}={argv[i + 1]}')
            i += 2
        else:
            out.append(tok)
            i += 1
    return out


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog='query.py',
        description='Query 12306 train tickets: schedule, remaining tickets, prices',
        allow_abbrev=False,
        epilog='--seat accepts comma-separated types: swz,zy,ze,rw,dw,yw,yz,wz',
    )
    parser.add_argument('from_station', metavar='from', help='Departure station / city')
    parser.add_argument('to_station', metavar='to', help='Arrival station / city')
    parser.add_argument('-d', '--date', default=None, help='Travel date (default: today)')
    parser.add_argument('-t', '--type', default='', help='Filter train types (combinable, e.g. GD)')
    parser.add_argument('--depart', default=None, help='Depart time range (e.g. 08:00-12:00, 18:00-)')
    parser.add_argument('--arrive', default=None, help='Arrive time range (e.g. -18:00, 14:00-20:00)')
    parser.add_argument('--max-duration', dest='max_duration', default=None,
                        help='Max travel time (e.g. 2h, 90m, 1h30m)')
    parser.add_argument('--available', action='store_true', help='Only show bookable trains')
    parser.add_argument('--seat', default=None,
                        help='Only show trains with tickets for given seats (comma-separated)')
    parser.add_argument('-f', '--format', default='html', choices=['html', 'md'],
                        help='Output format (default: html)')
    parser.add_argument('-o', '--output', default=None, help='Output file path (html mode only)')
    parser.add_argument('--json', action='store_true', help='Output raw JSON')
    return parser.parse_args(_normalize_argv(list(sys.argv[1:] if argv is None else argv)))


# --- Time & duration helpers ---

def parse_time(s):
    """'HH:MM' -> minutes since midnight; None on malformed input."""
    try:
        h, m = (int(x) for x in s.split(':')[:2])
    except (ValueError, AttributeError):
        return None
    return h * 60 + m


def parse_time_range(s):
    if not s:
        return None
    lo_s, _, hi_s = s.partition('-')
    lo = parse_time(lo_s) if lo_s else 0
    hi = parse_time(hi_s) if hi_s else 24 * 60
    if lo is None or hi is None:
        _die(f'Invalid time range: {s}')
    return lo, hi


def parse_duration_limit(s):
    if not s:
        return None
    m = re.fullmatch(r'(?:(\d+)h)?(?:(\d+)m)?', s, re.IGNORECASE)
    if not m:
        return None
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)


def format_duration(raw):
    # raw from 12306: "01:30" or "00:45"
    parts = raw.split(':')
    try:
        h, m = int(parts[0]), int(parts[1])
    except (ValueError, IndexError):
        return raw
    return f'{h}h{m:02d}m' if h > 0 else f'{m}m'


def duration_minutes(raw):
    try:
        h, m = raw.split(':')[:2]
        return int(h) * 60 + int(m)
    except (ValueError, AttributeError):
        return None


# --- API ---

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def get_cookie():
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(
        'https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc', headers=HEADERS)
    try:
        resp = opener.open(req, timeout=30)
    except urllib.error.HTTPError as e:
        resp = e  # 3xx is raised as HTTPError when redirects are disabled
    try:
        cookies = resp.headers.get_all('Set-Cookie') or []
    finally:
        resp.close()
    return '; '.join(c.split(';')[0] for c in cookies)


def query_tickets(from_station, to_station, travel_date):
    cookie = get_cookie()
    params = urllib.parse.urlencode({
        'leftTicketDTO.train_date': travel_date,
        'leftTicketDTO.from_station': from_station['station_code'],
        'leftTicketDTO.to_station': to_station['station_code'],
        'purpose_codes': 'ADULT',
    })

    headers = dict(HEADERS)
    if cookie:
        headers['Cookie'] = cookie
    req = urllib.request.Request(
        f'https://kyfw.12306.cn/otn/leftTicket/query?{params}', headers=headers)

    with urllib.request.urlopen(req, timeout=30) as res:
        body = res.read().decode('utf-8', errors='replace')

    try:
        payload = json.loads(body)
    except ValueError:
        _die('Non-JSON response from 12306: ' + body[:500])

    data = payload.get('data') or {}
    if not data.get('result'):
        _die('No data returned: ' + json.dumps(payload, ensure_ascii=False)[:500])
    return data


# --- Parsing ---

def parse_ticket(raw, station_map):
    f = raw.split('|')

    def v(key):
        idx = F[key]
        val = f[idx] if idx < len(f) else ''
        return val if val else '--'

    from_code = v('fromCode')
    to_code = v('toCode')
    return {
        'trainNo': v('trainNo'), 'trainCode': v('trainCode'),
        'fromStation': station_map.get(from_code, {}).get('station_name') or from_code,
        'toStation': station_map.get(to_code, {}).get('station_name') or to_code,
        'departTime': v('departTime'), 'arriveTime': v('arriveTime'),
        'duration': v('duration'), 'canBuy': v('canBuy'), 'date': v('date'),
        'swz': v('swz'), 'tz': v('tz'), 'zy': v('zy'), 'ze': v('ze'),
        'gr': v('gr'), 'rw': v('rw'), 'dw': v('dw'),
        'yw': v('yw'), 'rz': v('rz'), 'yz': v('yz'), 'wz': v('wz'),
    }


def has_seat(val):
    return bool(val) and val not in ('--', '', '无')


# --- Filtering ---

def apply_filters(tickets, args):
    result = list(tickets)

    train_type_filter = (args.type or '').upper()
    if train_type_filter:
        chars = list(train_type_filter)
        result = [t for t in result if any(t['trainCode'].startswith(ch) for ch in chars)]

    depart_range = parse_time_range(args.depart)
    if depart_range:
        lo, hi = depart_range

        def _in_depart(t):
            m = parse_time(t['departTime'])
            return m is not None and lo <= m <= hi

        result = [t for t in result if _in_depart(t)]

    arrive_range = parse_time_range(args.arrive)
    if arrive_range:
        lo, hi = arrive_range

        def _in_arrive(t):
            m = parse_time(t['arriveTime'])
            return m is not None and lo <= m <= hi

        result = [t for t in result if _in_arrive(t)]

    max_dur = parse_duration_limit(args.max_duration)
    if max_dur:
        result = [t for t in result
                  if (d := duration_minutes(t['duration'])) is not None and d <= max_dur]

    if args.available:
        result = [t for t in result if t['canBuy'] == 'Y']

    if args.seat:
        seat_types = [s.strip().lower() for s in args.seat.split(',')]
        result = [t for t in result if all(has_seat(t.get(s)) for s in seat_types)]

    return result


# --- HTML output ---

CSS = r'''  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: -apple-system, "SF Pro Text", "Helvetica Neue", sans-serif; background: #f5f5f7; color: #1d1d1f; }
  .container { max-width: 1100px; margin: 0 auto; padding: 40px 20px; }
  header { text-align: center; margin-bottom: 32px; }
  h1 { font-size: 28px; font-weight: 600; letter-spacing: -0.5px; }
  h1 .arrow { margin: 0 12px; color: #86868b; font-weight: 300; }
  .meta { margin-top: 8px; color: #86868b; font-size: 15px; }
  .meta span + span::before { content: "\00b7"; margin: 0 8px; }
  .filters { margin-top: 6px; color: #0071e3; font-size: 13px; }
  .table-wrap { background: #fff; border-radius: 12px; overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,.08); }
  .empty { padding: 60px 20px; text-align: center; color: #86868b; font-size: 15px; }
  table { width: 100%; border-collapse: collapse; font-size: 14px; }
  thead { background: #fafafa; }
  th { padding: 12px 10px; font-weight: 500; color: #86868b; font-size: 12px; letter-spacing: 0.5px; border-bottom: 1px solid #f0f0f0; white-space: nowrap; }
  td { padding: 11px 10px; border-bottom: 1px solid #f5f5f5; text-align: center; white-space: nowrap; }
  tr:last-child td { border-bottom: none; }
  tr:hover { background: #fafbff; }
  .train-code { font-weight: 600; text-align: left; padding-left: 16px; }
  .type-g { color: #0071e3; }
  .type-d { color: #34c759; }
  .type-z { color: #af52de; }
  .type-t { color: #ff9500; }
  .type-k { color: #86868b; }
  .time { font-variant-numeric: tabular-nums; }
  .depart { font-weight: 600; }
  .arrow { margin: 0 4px; color: #c0c0c0; }
  .arrive { color: #6e6e73; }
  .duration { color: #86868b; font-variant-numeric: tabular-nums; }
  .na { color: #d2d2d7; }
  .available { color: #34c759; font-weight: 500; }
  .sold-out { color: #ff3b30; }
  .count { font-weight: 600; font-variant-numeric: tabular-nums; }
  .buy-yes { color: #34c759; font-weight: 500; }
  .buy-no { color: #ff3b30; font-weight: 500; }
  footer { text-align: center; margin-top: 24px; color: #c0c0c0; font-size: 12px; }'''


def _escape(s):
    return str(s).replace('&', '&amp;').replace('<', '&lt;')


def seat_cell(val):
    if not val or val == '--' or val == '':
        return '<td class="na">—</td>'
    if val == '无':
        return '<td class="sold-out">无</td>'
    if val == '有':
        return '<td class="available">有</td>'
    return f'<td class="count">{val}</td>'


def build_html(tickets, from_station, to_station, travel_date, filter_desc):
    e = _escape
    fn = e(from_station['station_name'])
    tn = e(to_station['station_name'])

    rows = []
    for t in tickets:
        swz = t['swz'] if t['swz'] != '--' else (t['tz'] if t['tz'] != '--' else '--')
        rw = t['rw'] if t['rw'] != '--' else (t['dw'] if t['dw'] != '--' else '--')
        type_class = (t['trainCode'][:1] or '').lower()
        buy_ok = t['canBuy'] == 'Y'
        buy_class = 'yes' if buy_ok else 'no'
        buy_text = '可购' if buy_ok else '售罄'
        code = e(t['trainCode'])
        depart = e(t['departTime'])
        arrive = e(t['arriveTime'])
        dur = format_duration(t['duration'])
        seats = (seat_cell(swz) + seat_cell(t['zy']) + seat_cell(t['ze']) + seat_cell(rw)
                 + seat_cell(t['yw']) + seat_cell(t['yz']) + seat_cell(t['wz']))
        rows.append(f'''      <tr>
        <td class="train-code type-{type_class}">{code}</td>
        <td class="time"><span class="depart">{depart}</span><span class="arrow">→</span><span class="arrive">{arrive}</span></td>
        <td class="duration">{dur}</td>
        {seats}
        <td class="buy-{buy_class}">{buy_text}</td>
      </tr>''')
    rows_html = '\n'.join(rows)

    filter_line = f'\n    <div class="filters">{e(filter_desc)}</div>' if filter_desc else ''

    if not tickets:
        table_block = '\n    <div class="empty">没有找到符合条件的列车</div>'
    else:
        table_block = f'''
    <table>
      <thead><tr>
        <th style="text-align:left;padding-left:16px">车次</th><th>时间</th><th>耗时</th>
        <th>商务/特等</th><th>一等座</th><th>二等座</th><th>软卧/动卧</th><th>硬卧</th><th>硬座</th><th>无座</th><th>状态</th>
      </tr></thead>
      <tbody>
{rows_html}
      </tbody>
    </table>'''

    now = datetime.now(_TZ_CN)
    stamp = f'{now.year}/{now.month}/{now.day} {now.hour:02d}:{now.minute:02d}:{now.second:02d}'

    return f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{fn} → {tn} 列车时刻表</title>
<style>
{CSS}
</style>
</head>
<body>
<div class="container">
  <header>
    <h1>{fn}<span class="arrow">→</span>{tn}</h1>
    <div class="meta"><span>{e(travel_date)}</span><span>{len(tickets)} 趟列车</span></div>{filter_line}
  </header>
  <div class="table-wrap">{table_block}
  </div>
  <footer>数据来源 12306 · {stamp}</footer>
</div>
</body>
</html>'''


# --- Markdown output ---

def build_markdown(tickets, from_station, to_station, travel_date, filter_desc):
    lines = []
    lines.append(f"## {from_station['station_name']} → {to_station['station_name']} | {travel_date} | {len(tickets)} 趟列车")
    if filter_desc:
        lines.append(f'> {filter_desc}')
    lines.append('')

    if not tickets:
        lines.append('没有找到符合条件的列车')
        return '\n'.join(lines)

    lines.append('| 车次 | 出发→到达 | 耗时 | 商务/特等 | 一等座 | 二等座 | 软卧/动卧 | 硬卧 | 硬座 | 无座 | 状态 |')
    lines.append('|------|-----------|------|-----------|--------|--------|-----------|------|------|------|------|')

    for t in tickets:
        swz = t['swz'] if t['swz'] != '--' else (t['tz'] if t['tz'] != '--' else '--')
        rw = t['rw'] if t['rw'] != '--' else (t['dw'] if t['dw'] != '--' else '--')
        buy = '✅' if t['canBuy'] == 'Y' else '❌'
        dur = format_duration(t['duration'])
        lines.append(
            f"| {t['trainCode']} | {t['departTime']}→{t['arriveTime']} | {dur} | {swz} | {t['zy']} | {t['ze']} "
            f"| {rw} | {t['yw']} | {t['yz']} | {t['wz']} | {buy} |"
        )
    return '\n'.join(lines)


def build_filter_desc(args, train_type_filter):
    parts = []
    if train_type_filter:
        parts.append(f'{train_type_filter} 字头')
    if args.depart:
        parts.append(f'出发 {args.depart}')
    if args.arrive:
        parts.append(f'到达 {args.arrive}')
    if args.max_duration:
        parts.append(f'耗时 ≤ {args.max_duration}')
    if args.available:
        parts.append('仅可购')
    if args.seat:
        parts.append(f'有票: {args.seat}')
    return ' | '.join(parts) if parts else ''


# --- Main ---

def main(argv=None):
    args = parse_args(argv)
    from_name, to_name = args.from_station, args.to_station

    date = args.date or datetime.now(_TZ_CN).strftime('%Y-%m-%d')
    train_type_filter = (args.type or '').upper()

    station_data = load_stations()
    from_station = resolve_station(station_data, from_name)
    to_station = resolve_station(station_data, to_name)
    if not from_station:
        _die(f'Station not found: {from_name}')
    if not to_station:
        _die(f'Station not found: {to_name}')

    print(
        f"Querying: {from_station['station_name']}({from_station['station_code']}) → "
        f"{to_station['station_name']}({to_station['station_code']}) on {date}",
        file=sys.stderr,
    )

    data = query_tickets(from_station, to_station, date)
    tickets = [parse_ticket(r, station_data['STATIONS']) for r in data['result']]
    filtered = apply_filters(tickets, args)

    fmt = (args.format or 'html').lower()
    filter_desc = build_filter_desc(args, train_type_filter)

    if args.json:
        print(json.dumps(filtered, ensure_ascii=False, indent=2))
    elif fmt == 'md':
        print(f'{len(filtered)}/{len(tickets)} trains matched.', file=sys.stderr)
        print(build_markdown(filtered, from_station, to_station, date, filter_desc))
    else:
        html = build_html(filtered, from_station, to_station, date, filter_desc)
        out_path = args.output or os.path.join(
            BASE_DIR, '..', 'data',
            f"{from_station['station_name']}-{to_station['station_name']}-{date}.html",
        )
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, 'w', encoding='utf-8') as f:
            f.write(html)
        print(f'{len(filtered)}/{len(tickets)} trains matched. Saved to {out_path}', file=sys.stderr)
        print(out_path)


if __name__ == '__main__':
    main()
