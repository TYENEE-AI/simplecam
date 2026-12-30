"""Portable CAD boundary tests. No CAD apps, servers or downloads required."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'skills/simplecam/scripts'))
from simplecam import authority, exchange, intent, loop
from simplecam.common import read, save, sha
from simplecam.walkthrough import EXAMPLES


class Contract(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.path = self.root/'case.json'
        self.c = read(EXAMPLES/'bushing.json')
        self.stock = self.root/'pin.step'
        self.stock.write_bytes(b'planning identity only')
        self.c['parts'][0].update(file=self.stock.name, sha256=sha(self.stock))

    def job(self):
        save(self.path, self.c)
        return exchange.plan(self.path)[2]

    def test_owner_registration(self):
        for name in ('SimpleCADAPI','SolidCraft','text-to-cad','external.design'):
            self.c['design']['cad']['provider'] = self.c['dfma']['drivers'][0]['owner'] = name
            job = self.job()
            self.assertEqual(job['provider'], authority.canonical(name))
            self.assertEqual(job['outputs'], ['sleeve'])
            self.assertEqual(job['order']['parameters'][0]['value_mm'], 5.375)
            self.assertFalse(job['physical_release'])

    def test_read_only_and_stock(self):
        for allowed in ([],['pin'],['pin','sleeve'],['sleeve','sleeve']):
            self.c['design']['cad']['editable_parts'] = allowed
            with self.assertRaises(ValueError):
                self.job()

    def test_bad_owner(self):
        for k in ('Agent','SimpleCAE','Genovate','SimpleCAM','step','cmd /c whoami','../bad',''):
            self.c['design']['cad']['provider'] = self.c['dfma']['drivers'][0]['owner'] = k
            with self.assertRaises(ValueError):
                self.job()

    def test_inconsistent_owner(self):
        self.c['design']['cad']['provider'] = 'solidcraft'
        with self.assertRaises(ValueError):
            self.job()

    def test_null_is_not_a_legacy_owner(self):
        self.c['design']['cad'] = None
        with self.assertRaises(ValueError):
            self.job()
        with self.assertRaises(ValueError):
            authority.resolve(self.c)

    def test_native_publish_is_scoped(self):
        self.c['design']['cad']['editable_parts'] = []
        self.c['dfma']['drivers'][0]['auto'] = False
        self.c['fits'][0]['features'][0]['mm'] = 5.375
        self.c['fits'][0]['values_mm'][0] = 5.375
        shape = self.root / 'other.step'
        shape.write_bytes(b'owner')
        self.c['parts'][1].update(intent.reference(shape))
        self.c['fits'][0]['source_hashes'] = {p['id']:p['sha256'] for p in self.c['parts']}
        order = self.root/'order.json'
        save(order,intent.draft(self.c))
        with self.assertRaisesRegex(ValueError,'not authorized'):
            intent.publish(self.c,order,self.root,self.root,{'sleeve':intent.reference(order)})

    def test_bad_pending_outputs(self):
        for pending in ('sleeve', ['sleeve','sleeve'], [None], ['pin']):
            self.c['design']['pending_rebuild'] = pending
            with self.assertRaises(ValueError):
                self.job()

    def test_no_execution_keys(self):
        self.c['design']['cad']['command'] = 'external'
        with self.assertRaises(ValueError):
            self.job()

    def test_new_profile_recomputes(self):
        first = self.job()
        self.c['machine']['tolerances']['offset'] = .025
        other = self.job()
        self.assertNotEqual(first['request_sha256'], other['request_sha256'])
        self.assertNotEqual(first['order']['parameters'], other['order']['parameters'])
        self.c['machine']['tolerances']['printed'] = .5
        self.assertIsNone(self.job())

    def test_manual_approval(self):
        self.c['dfma']['drivers'][0]['auto'] = False
        self.assertIsNone(self.job())
        result = exchange.handoff(self.path, self.root/'handoff')
        self.assertEqual(result['status'],'approval_required')
        self.assertFalse((self.root/'handoff/request.json').exists())

    def test_untouched_and_no_overwrite(self):
        self.job()
        before = sha(self.path)
        d = self.root/'output'
        info = exchange.handoff(self.path, d)
        self.assertEqual(read(info['request']), exchange.plan(self.path)[2])
        self.assertEqual(sha(self.path), before)
        with self.assertRaises(ValueError):
            exchange.handoff(self.path, d)

    def test_pinned_stock(self):
        self.job()
        self.stock.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.job()

    def test_changed_work_order(self):
        order = self.root/'order.json'
        save(order, self.job())
        self.c['revision'] = 'changed'
        save(self.path, self.c)
        with self.assertRaisesRegex(ValueError,'过期'):
            exchange.receive(self.path, order, self.root/'missing.json', self.root/'out')

    def package(self):
        j = self.job()
        path = self.root/'request.json'
        save(path, j)
        native = self.root/'draft.py'
        native.write_bytes(b'editable')
        result = exchange.pack(path, [('sleeve', self.stock, native)], self.root/'pack')
        return j, Path(result['returned'])

    def test_changed_return(self):
        order, path = self.package()
        for key, value in [('provider','wrong'),('schema','x'),('request_sha256','0'*64),('parts',{}),('command','extra')]:
            body = read(path)
            save(path, dict(body, **{key:value}))
            with self.assertRaises(ValueError):
                exchange._returned(order, path)
            save(path, body)

    def test_restricted_paths(self):
        order, path = self.package()
        body = read(path)
        for name in ('../pin.step', str(self.stock.resolve()),'Z:/pin.step','fake.step:stream'):
            body['parts']['sleeve']['step']['file'] = name
            save(path, body)
            with self.assertRaises(ValueError):
                exchange._returned(order, path)

    def test_native_type(self):
        order, path = self.package()
        order['provider'] = 'solidcraft'
        save(path, dict(read(path),provider='solidcraft'))
        with self.assertRaisesRegex(ValueError, '原生'):
            exchange._returned(order,path)

    def test_modified_files(self):
        order, path = self.package()
        records = exchange._returned(order, path)
        Path(records['sleeve']['step']['file']).write_bytes(b'newer')
        with self.assertRaises(ValueError):
            exchange._returned(order, path)

    def test_tight_fit_respects_measurement_resolution(self):
        try:
            import build123d as bd
        except ImportError:
            self.skipTest('geometry environment required')
        from simplecam import sections, fits
        hole, pin = self.root/'hole.step', self.stock
        bd.export_step(bd.Pos(0,0,4)*bd.Cylinder(2.5,16),pin)
        bd.export_step(bd.Pos(0,0,4)*(bd.Cylinder(7,8)-bd.Cylinder(5.45/2,10)),hole)
        self.c['parts'][0].update(intent.reference(pin))
        self.c['parts'][1].update(intent.reference(hole))
        for part, profile in [(dict(self.c['parts'][1],bounds_mm=[2]*3),{}),
                              (self.c['parts'][1],dict(usable_mm=[13,14,8]))]:
            with self.assertRaisesRegex(ValueError, '包络'):
                exchange._envelope(part,self.root,profile)
        self.c['fits'][0].update(min_mm=.205,max_mm=.615)
        self.job()
        candidate = exchange.plan(self.path)[1]['candidate']
        self.assertEqual(candidate['fits'][0]['values_mm'][0],5.46)
        ctx = dict(root=self.root,profile=self.c['machine'],parts={p['id']:p for p in self.c['parts']})
        self.assertEqual(fits.check(candidate,ctx)[0]['status'],'pass')
        self.assertEqual(next(sections.probe(candidate,ctx))['status'],'blocked')
        candidate['fits'][0].update(min_mm=.21)
        self.assertEqual(next(sections.probe(candidate,ctx))['status'],'unknown')

    def test_geometry_positive_and_false_receipt(self):
        try:
            import build123d as bd
        except ImportError:
            self.skipTest('geometry environment required')
        bd.export_step(bd.Pos(0,0,4)*bd.Cylinder(2.5,16), self.stock)
        self.c['parts'][0].update(sha256=sha(self.stock))
        order = self.job()
        path = self.root/'request.json'
        save(path, order)
        for wrong in (False, True):
            d = self.root/str(wrong)
            d.mkdir()
            size = 4.8 if wrong else order['order']['parameters'][0]['value_mm']
            native = d/'bore.py'
            native.write_text(str(size))
            bd.export_step(bd.Pos(0,0,4)*(bd.Cylinder(7,8)-bd.Cylinder(size/2,10)), d/'part.step')
            returned = exchange.pack(path,[('sleeve', d/'part.step', native)],d/'package')
            with patch('simplecam.manufacture.interpreter', side_effect=ValueError('no extra CAD')):
                result = exchange.receive(self.path,path,returned['returned'],d/'result')
            self.assertEqual(result['closed'], [] if wrong else ['seat'])
            self.assertEqual(result['loop_status'], 'rejected' if wrong else 'verified_fit')
            self.assertFalse(result['physical_release'])
            self.assertIn('dfm.missing', [x['code'] for x in read(result['report'])['findings']])
            intent.verify(read(result['case']),Path(result['case']).parent)
            if not wrong:
                self.assertTrue(loop.verified(Path(result['case']).parent))
                trace = Path(result['case']).parent
                repair = read(trace/'decision.json')
                unknown = read(result['report'])
                unknown['codesign']['stages']['intent']['status'] = 'unknown'
                assessment = loop._measure(repair['preflight'],unknown,repair)
                self.assertEqual(assessment['closed'],[])
                _, decision, reissued = exchange.plan(result['case'])
                self.assertEqual(decision['action'], 'no_edit')
                self.assertIsNone(reissued)


if __name__ == '__main__':
    unittest.main()
