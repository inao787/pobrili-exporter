import os
import ipaddress
from datetime import datetime
import requests

URL = 'https://xn--90aoalmfj.xn--p1ai/api/check'

def parse(data, ip):
    if data['ip'] != ip or data['port'] != 443:
        raise ValueError('Unexpected target or port')
    stamp = datetime.fromisoformat(data['checked_at'].replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('Missing timezone')
    if not isinstance(data['ru'], list) or not data['ru']:
        raise ValueError('Missing Russian probes')
    rows = []
    seen = set()
    for region, probes in [('RU', data['ru']), ('FOREIGN', [data['world']])]:
        for p in probes:
            label = p['label']
            if not isinstance(label, str) or not label or (region, label) in seen:
                raise ValueError('Invalid or duplicate probe')
            seen.add((region, label))
            if type(p['failed']) is not bool:
                raise ValueError('Invalid failed flag')
            row = dict(region=region, probe=label, valid=not p['failed'], verdict=p.get('verdict', ''))
            if row['valid']:
                for name, value in [('icmp', p['icmp']['alive']), ('tcp', p['tls']['tcp_open']), ('tls', p['tls']['handshake'])]:
                    if type(value) is not bool:
                        raise ValueError('Invalid measurement')
                    row[name] = value
                for name, value in [('loss', p['icmp'].get('loss')), ('rtt', p['icmp'].get('rtt_avg')), ('tls_duration', p['tls'].get('ms'))]:
                    if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
                        row[name] = value if name == 'loss' else value / 1000
            rows.append(row)
    return rows, stamp.timestamp(), data.get('verdict', '')

def check(address, timeout):
    ip = str(ipaddress.ip_address(address))
    response = requests.post(os.getenv('PROBE_API_URL', URL), json={'ip': ip}, timeout=timeout, allow_redirects=False)
    response.raise_for_status()
    return parse(response.json(), ip)
