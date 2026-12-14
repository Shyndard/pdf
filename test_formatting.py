"""Regression tests for text formatting. Run: python -m unittest test_formatting"""
import unittest
import pymupdf as pdf
import engine as app

class FormattingTests(unittest.TestCase):
    def setUp(self):
        with pdf.open() as doc:
            p=doc.new_page(width=600,height=800)
            p.draw_rect(pdf.Rect(60,60,550,150),fill=(.9,.95,1),color=None)
            p.insert_text((80,100),'Edit me',fontsize=12,fontname='helv')
            p.insert_text((80,230),'Keep me',fontsize=11)
            app.STATE.update(data=doc.tobytes(),name='test.pdf',undo=[],redo=[],rev=0)
    def edit(self,**kw):
        return app.edit(dict(page=0,rev=app.STATE['rev'],span=0,action='replace',text='New text',**kw))
    def test_style_and_multiline(self):
        with app.document() as d:
            original=app.span_style(app.spans(d[0])[0]);self.assertEqual(original['size'],12);self.assertEqual(original['family'],'helv')
        style=dict(family='tiro',size=24,color='#a02030',bold=True,italic=True,spacing=1.5,align='left')
        app.edit(dict(page=0,rev=0,span=0,action='replace',text='New text\nSecond line',style=style))
        with app.document() as d:
            ss=app.spans(d[0]); a=next(s for s in ss if s['text']=='New text');b=next(s for s in ss if s['text']=='Second line')
            self.assertEqual(a['size'],24);self.assertEqual(a['color'],0xa02030);self.assertTrue(a['flags']&16);self.assertTrue(a['flags']&2);self.assertIn('Times',a['font']);self.assertAlmostEqual(b['origin'][1]-a['origin'][1],36);self.assertIn('Keep me',d[0].get_text());self.assertNotIn('Edit me',d[0].get_text());self.assertTrue(d[0].get_drawings());self.assertEqual(len(app.STATE['undo']),1)
    def test_alignment(self):
        for align in ['left','center','right']:
            self.setUp()
            with app.document() as d:r=pdf.Rect(app.spans(d[0])[0]['bbox'])
            app.edit(dict(page=0,rev=0,span=0,action='replace',text='A',style=dict(family='cour',size=10,align=align)))
            with app.document() as d:
                a=next(s for s in app.spans(d[0]) if s['text']=='A'); x=a['origin'][0];w=pdf.Font('cour').text_length('A',fontsize=10)
                self.assertAlmostEqual(x, {'left':r.x0,'center':(r.x0+r.x1-w)/2,'right':r.x1-w}[align],places=3)
    def test_overflow_keeps_original(self):
        data=app.STATE['data']
        with self.assertRaises(ValueError):self.edit(style=dict(size=300))
        self.assertEqual(app.STATE['data'],data);self.assertEqual(app.STATE['rev'],0)
    def test_delete_and_history(self):
        old=app.STATE['data'];app.edit(dict(page=0,rev=0,span=0,action='delete_text'))
        with app.document() as d:self.assertNotIn('Edit me',d[0].get_text());self.assertIn('Keep me',d[0].get_text());self.assertTrue(d[0].get_drawings())
        self.assertEqual(app.STATE['undo'][-1],old)
    def test_rotated_page(self):
        with app.document() as d:d[0].set_rotation(90);app.STATE['data']=d.tobytes()
        self.edit(style=dict(size=24))
        with app.document() as d:self.assertIn('New text',d[0].get_text());self.assertEqual(d[0].rotation,90)

if __name__=='__main__':unittest.main()
