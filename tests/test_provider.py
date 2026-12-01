import unittest
from unittest.mock import patch
from provider import parse, check
from exporter import classify

def fixture(blocked):
    def probe(label, alive, tls, verdict):
        return dict(label=label, failed=False, verdict=verdict, icmp=dict(alive=alive, loss=0 if alive else 100, rtt_avg=49.55 if alive else 0), tls=dict(tcp_open=tls, handshake=tls, ms=255.1 if tls else 5001.1))
    return dict(ip='95.85.230.140' if blocked else '179.253.85.139', port=443, checked_at='2026-11-30T21:43:43Z' if blocked else '2026-11-30T21:45:06Z', verdict='blocked' if blocked else 'clean', ru=[probe('Дата-центр', True, not blocked, 'blocked_tls' if blocked else 'clean')]+[probe(p,not blocked,not blocked,'blocked' if blocked else 'clean') for p in ('Beeline','Tele2','MTS')], world=probe('Зарубеж',True,True,''))

class Tests(unittest.TestCase):
    def test_blocked(self):
        d=fixture(True); self.assertEqual(list(classify(parse(d,d['ip'])[0]).values()), [1]*4)
    def test_clean(self):
        d=fixture(False); self.assertEqual(list(classify(parse(d,d['ip'])[0]).values()), [0]*4)
    def test_failed_probe(self):
        d=fixture(True); d['ru'][0]['failed']=True; self.assertNotIn('Дата-центр',classify(parse(d,d['ip'])[0]))
    def test_failed_control(self):
        d=fixture(True); d['world']['failed']=True; self.assertEqual(classify(parse(d,d['ip'])[0]),{})
    def test_control_down(self):
        d=fixture(True); d['world']['tls']['handshake']=False; self.assertEqual(classify(parse(d,d['ip'])[0]),{})
    @patch('provider.requests.post')
    def test_request(self, post):
        d=fixture(False); post.return_value.json.return_value=d; check(d['ip'],60); self.assertEqual(post.call_args.kwargs['json'], {'ip':d['ip']})
