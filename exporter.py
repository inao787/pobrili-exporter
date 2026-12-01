import logging
import time
import threading
import yaml
import ipaddress
from prometheus_client import start_http_server, REGISTRY
from prometheus_client.core import GaugeMetricFamily
from provider import check

logging.basicConfig(level=logging.INFO)
state = {}
lock = threading.Lock()

def classify(rows):
    world = next(r for r in rows if r['region'] == 'FOREIGN')
    if not world['valid'] or not world['tls']:
        return {}
    return {r['probe']: int(not r['tls'] and r['verdict'] in ('blocked', 'blocked_tls')) for r in rows if r['region'] == 'RU' and r['valid'] and (r['tls'] or r['verdict'] in ('blocked', 'blocked_tls'))}

class Collector:
    def __init__(self, config):
        self.config = config
    def collect(self):
        specs = {
            'probe_tls_success': ('TLS handshake success', ['target','region','probe']),
            'probe_icmp_success': ('ICMP success', ['target','region','probe']),
            'probe_tcp_success': ('TCP connection success', ['target','region','probe']),
            'probe_valid': ('Probe completed', ['target','region','probe']),
            'probe_icmp_loss_percent': ('ICMP loss percent', ['target','region','probe']),
            'probe_icmp_rtt_seconds': ('Mean ICMP RTT seconds', ['target','region','probe']),
            'probe_tls_duration_seconds': ('TLS attempt duration seconds', ['target','region','probe']),
            'probe_verdict': ('API verdict info', ['target','region','probe','verdict']),
            'target_verdict': ('API overall verdict info', ['target','verdict']),
            'block_suspected': ('Possible regional filtering', ['target','probe']),
            'check_success': ('Latest API result valid', ['target']),
            'last_success_timestamp_seconds': ('Last successful API check timestamp', ['target']),
            'check_duration_seconds': ('Latest request duration', ['target']),
        }
        m = {k: GaugeMetricFamily('tspu_'+k, desc, labels=labels) for k,(desc,labels) in specs.items()}
        with lock:
            snapshot = dict(state)
        for target in self.config['targets']:
            name = target['name']; s = snapshot.get(name, {})
            m['check_success'].add_metric([name], int(s.get('ok', False)))
            m['last_success_timestamp_seconds'].add_metric([name], s.get('timestamp', 0))
            if 'duration' in s:
                m['check_duration_seconds'].add_metric([name], s['duration'])
            if not s.get('ok'): continue
            verdict = lambda v: v if v in ('clean','blocked','blocked_tls') else 'unknown'
            m['target_verdict'].add_metric([name, verdict(s['verdict'])], 1)
            for r in s['rows']:
                labels = [name,r['region'],r['probe']]
                m['probe_valid'].add_metric(labels, int(r['valid']))
                if not r['valid']: continue
                for key, field in [('tls','probe_tls_success'),('tcp','probe_tcp_success'),('icmp','probe_icmp_success'),('loss','probe_icmp_loss_percent'),('rtt','probe_icmp_rtt_seconds'),('tls_duration','probe_tls_duration_seconds')]:
                    if key in r: m[field].add_metric(labels, float(r[key]))
                m['probe_verdict'].add_metric(labels+[verdict(r['verdict'])], 1)
            for probe, value in classify(s['rows']).items():
                m['block_suspected'].add_metric([name,probe], value)
        yield from m.values()

def worker(config):
    while True:
        start = time.monotonic()
        for target in config['targets']:
            name = target['name']; begin = time.monotonic()
            try:
                rows, stamp, verdict = check(target['address'], config['check_timeout'])
                if not -60 <= time.time()-stamp <= config.get('max_result_age', 420):
                    raise ValueError('Stale or future API result')
                result = dict(ok=True, rows=rows, timestamp=stamp, verdict=verdict)
            except Exception:
                logging.exception('Check failed: %s', name)
                with lock: previous = state.get(name, {}).get('timestamp', 0)
                result = dict(ok=False, timestamp=previous)
            result['duration'] = time.monotonic()-begin
            with lock: state[name] = result
            time.sleep(config.get('request_spacing', 2))
        time.sleep(max(1, config['check_interval']-(time.monotonic()-start)))

if __name__ == '__main__':
    with open('config.yml') as f: config = yaml.safe_load(f)
    names = [t['name'] for t in config['targets']]
    if not names or len(set(names)) != len(names): raise ValueError('Target names must be unique and nonempty')
    for t in config['targets']: ipaddress.ip_address(t['address'])
    REGISTRY.register(Collector(config))
    start_http_server(config['exporter_port'])
    worker(config)
