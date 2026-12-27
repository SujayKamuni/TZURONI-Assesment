from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH as Align
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from pathlib import Path
import csv, collections, xml.etree.ElementTree as ET
from datetime import datetime
from functools import lru_cache
@lru_cache(None)
def data(name):
    with open('reports/'+name+'.csv',encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))
def get(name,**kw):
    rows=[r for r in data(name) if all(r[k]==v for k,v in kw.items())]
    assert len(rows)==1,(name,kw,len(rows))
    return rows[0]
def f(v):return f'{float(v):,.2f}'
def pct(v):return f(v)+'%'
def pair(r,acc,err):return pct(r[acc])+' / '+f(r[err])
stock=data('market_overview')
names={i['code']:i['name'].replace(' Corporation','').replace(' Holdings','').replace(' Group','') for i in stock}
codes=sorted(names,key=lambda c:(len(c),c))
suites=ET.parse('tmp/word/check.xml')
counts=collections.Counter(n.get('classname').split('test_')[-1] for n in suites.iter('testcase'))
assert sum(counts.values())==122 and all(not list(suites.iter(x)) for x in ['failure','error','skipped'])
assert len(stock)==10 and sum(int(r['mentions']) for r in stock)==484 and sum(int(r['articles']) for r in stock)==99
assert all(r['position']=='Withheld' and r['target_session']=='2026-12-28' for r in stock)
doc=Document()
doc.core_properties.title='Market Lens testing and validation results'
doc.core_properties.author='Market Lens'
sec=doc.sections[0]
sec.page_width=Inches(8.27);sec.page_height=Inches(11.69)
sec.top_margin=Inches(.78);sec.bottom_margin=Inches(.8)
sec.left_margin=sec.right_margin=Inches(.83)
sec.footer_distance=Inches(.39)
for sty,size,bold,color,pre,post in [('Normal',12,False,'20282D',0,7),('Title',22,True,'000000',0,11),('Heading 1',21,True,'101B20',0,11),('Heading 2',14,True,'141414',10,5)]:
    s=doc.styles[sty];s.font.name='Times New Roman';s.font.size=Pt(size);s.font.color.rgb=RGBColor.from_string(color);s.font.bold=bold
    pf=s.paragraph_format;pf.space_before=Pt(pre);pf.space_after=Pt(post);pf.line_spacing=1.08
    for elm in s._element.xpath('.//w:pBdr'):elm.getparent().remove(elm)
    for el in s._element.xpath('.//w:rFonts'):
        for attr in list(el.attrib):
            if 'theme' in attr.lower():del el.attrib[attr]
footer=sec.footer.paragraphs[0];footer.alignment=Align.RIGHT
def small(p,s):
    r=p.add_run(s);r.font.name='Times New Roman';r.font.size=Pt(9.5);r.font.color.rgb=RGBColor.from_string('4D6269')
def page(t):
    h=doc.add_heading(t,1);h.paragraph_format.page_break_before=True
def sub(t):doc.add_heading(t,2)
def p(t,lead=''):
    z=doc.add_paragraph()
    if lead:z.add_run(lead+' ').bold=True
    z.add_run(t)
def note(s):
    a=doc.add_paragraph();a.paragraph_format.space_before=Pt(5);small(a,s)
def table(head,body,widths,left=(0,),bold=(),sz=10.5):
    tbl=doc.add_table(rows=0,cols=len(head));tbl.autofit=False;tbl.alignment=WD_TABLE_ALIGNMENT.CENTER
    ww=[Inches(6.59*x/sum(widths)) for x in widths]
    for col,w in zip(tbl.columns,ww):col.width=w
    borders=OxmlElement('w:tblBorders')
    for k in ['insideH','bottom']:
        a=OxmlElement('w:'+k)
        for attr,v in [('val','single'),('sz','4'),('color','CDD6D8')]:a.set(qn('w:'+attr),v)
        borders.append(a)
    tbl._tbl.tblPr.append(borders)
    for i,line in enumerate([head]+body):
        assert len(line)==len(head)
        row=tbl.add_row()
        pr=row._tr.get_or_add_trPr();pr.append(OxmlElement('w:cantSplit'))
        if not i:pr.append(OxmlElement('w:tblHeader'))
        for j,(cell,v) in enumerate(zip(row.cells,line)):
            cell.width=ww[j];cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
            if i==0:
                sh=OxmlElement('w:shd');sh.set(qn('w:fill'),'E6EDEF');cell._tc.get_or_add_tcPr().append(sh)
            a=cell.paragraphs[0];a.alignment=Align.LEFT if j in left else Align.RIGHT
            fmt=a.paragraph_format;fmt.line_spacing=1.03;fmt.space_before=Pt(3.2);fmt.space_after=Pt(3.2)
            r=a.add_run(str(v));r.bold=i==0 or i in bold;r.font.size=Pt(sz if i else min(sz,10))
    a=doc.add_paragraph();a.paragraph_format.space_after=Pt(0);a.paragraph_format.line_spacing=Pt(4)
doc.add_paragraph('Market Lens testing and validation','Title')
p('27 December 2026   |   Five Hong Kong stocks and five South Korean stocks')
p('Overnight market data improved forecasts of the next closing price. Adding sentiment helped predict direction in a historical test, but slightly increased the average price error. Its value in live forecasts remains unproven.')
sub('How we tested the forecasts')
p('We tested 240 trading days per stock in date order. Each model learned only from outcomes already known at the time. We used the first 180 days for validation and the last 60 for the final comparison. These dates had already been reviewed during development.')
p('A direction was correct if the model predicted whether the price rose, fell or stayed flat. We measured the average price error in basis points (bp). An error of 1% equals 100 bp. Lower error is better.')
sub('Results on the same 600 forecasts')
table(['Forecast method','Correct calls','Accuracy','Average error'],[
['Repeat the last close','5','0.83%','236.94 bp'],
['Use local prices only','270','45.00%','248.18 bp'],
['Add overnight market data','365','60.83%','218.74 bp'],
['Also use Toyota and Honda for Kia','370','61.67%','215.94 bp']],[2.98,1.12,1.08,1.41],bold=(4,),sz=11)
p('The revised model increased correct calls from 26 to 31 out of 60. Its average price error fell from 2,326 to 2,040 KRW.','Kia.')
p('Across 2,400 cases, the alternative model raised accuracy from 60.58% to 61.29%. Error rose from 237.76 to 238.00 bp, so we kept the existing model.','Other models.')
sub('What sentiment added')
p('We compared the same 404 forecasts with and without scores from social posts and news. Accuracy rose from 60.64% to 64.11%, but error rose from 217.97 to 218.83 bp. Seven of the 14 extra correct calls came on one day.')
p('We collected the text later, so we cannot confirm when it first became available. Only 36 cases had two social platforms plus news, the minimum for live forecasts.')
sub('What remains to be verified')
p('All 122 software tests passed. We recorded ten forecasts for 28 December before the markets opened. Their actual closing prices were still pending on the report date.')
out=Path('output/Market-Lens-Validation-Summary.docx')
doc.save(out)
