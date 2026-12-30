"""Offline display must neither require a service nor mutate the decision evidence."""
import sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_contacts import specimen,setup
from simplecam import contacts,view3d
from simplecam.common import digest

class Viewer(unittest.TestCase):
    def test_viewer_is_portable_and_escapes_untrusted_names(self):
        c=specimen()
        c['project']='</script><script>bad()</script>'
        ctx=setup(c)
        report=contacts.analyze(c,ctx)
        before=digest(report)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'witness.html'
            manifest=view3d.write(c,ctx,report,p)
            out=p.read_text(encoding='utf8')
            self.assertEqual((manifest['meshes'],manifest['pairs']),(2,1))
            self.assertFalse(manifest['errors'])
            self.assertNotIn(c['project'],out)
            self.assertIn(before,out)
            self.assertEqual(digest(report),before)
            self.assertNotIn('<script src=',out)
            self.assertNotIn('fetch(',out)

    def test_missing_pair_is_not_silently_hidden(self):
        c=specimen()
        c['project']='bench'
        ctx=setup(c)
        report=contacts.analyze(c,ctx)
        report['pairs'][0].update(witness=None,error='insufficient input')
        with tempfile.TemporaryDirectory() as tmp:
            manifest=view3d.write(c,ctx,report,Path(tmp)/'detail.html')
            self.assertEqual(manifest['pairs'],1)
            self.assertEqual(manifest['errors'][0]['reason'],'insufficient input')
            report['pairs']=[]
            self.assertEqual(view3d.write(c,ctx,report,Path(tmp)/'empty.html')['pairs'],0)
if __name__=='__main__':unittest.main()
