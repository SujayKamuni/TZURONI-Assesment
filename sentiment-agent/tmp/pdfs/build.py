"""Render the two-page frozen review brief from locally verified report tables."""
from pathlib import Path
import csv
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics as fm
from reportlab.pdfbase.ttfonts import TTFont
from pypdf import PdfReader

for face,f in [('reg','segoeui'),('bold','segoeuib')]:
    fm.registerFont(TTFont(face,'C:/Windows/Fonts/'+f+'.ttf'))
W,H=A4
def rows(name):
    with open('reports/'+name+'.csv',newline='',encoding='utf-8-sig') as fi:
        return list(csv.DictReader(fi))
def one(name,**kw):
    v=[r for r in rows(name) if all(r[k]==str(t) for k,t in kw.items())]
    assert len(v)==1
    return v[0]
data=rows('market_overview')
trial=rows('prospective_trials')
assert len(trial)==10 and all(r['status']=='pending' for r in trial)
assert [sum(int(r[k]) for r in data) for k in ('mentions','articles')]==[484,99]
out=Path('output/pdf/Market-Lens-results.pdf')
c=canvas.Canvas(str(out),pagesize=A4)
c.setTitle('Market Lens | Next-session forecasts and sentiment validation')
c.setAuthor('Market Lens')
ink='#142F3A'; quiet='#48636F'; teal='#006E60'; warm='#9D4D27'
sky='#DBF4ED'; mist='#F1F5F6'; line='#D4E1E4'; white='#FFFFFF'; gold='#FFC883'
def box(x,y,w,h,color):
    c.setFillColor(HexColor(color)); c.rect(x,H-y-h,w,h,fill=1,stroke=0)
def label(x,y,s,size=10,color=ink,b=False,right=False,center=False,maxw=None):
    f='bold' if b else 'reg'
    w=fm.stringWidth(s,f,size)
    if maxw and w>maxw: raise ValueError((s,w,maxw))
    if right:x-=w
    if center:x-=w/2
    if x<3 or x+w>W-3:raise ValueError((x,s,w))
    c.setFillColor(HexColor(color)); c.setFont(f,size);c.drawString(x,H-y,s)
def para(x,y,t,width,size=10.4,dy=15,color=quiet,b=False):
    s=''
    for word in t.split():
        tmp=(s+' '+word).strip()
        if fm.stringWidth(tmp,'bold' if b else 'reg',size)>width:
            label(x,y,s,size,color,b)
            s=word
            y+=dy
        else:s=tmp
    if s:label(x,y,s,size,color,b)
    return y
def rule(y):box(38,y,W-76,.7,line)
def header(page,title,deck):
    box(0,0,W,122,ink)
    box(38,25,5,12,'#88DFC6')
    label(50,35,'MARKET LENS    /    HKEX + KRX',9.5,sky,True)
    label(W-38,35,'RESEARCH SNAPSHOT     27 DEC 2026',9,sky,False,True)
    label(37,74,title,24,white,True)
    label(39,99,deck,10.5,'#D2E5E9')
    rule(801)
    label(38,820,'MARKET LENS     /     '+('FORECASTS' if page==1 else 'VALIDATION'),8.5,quiet,True)
    label(W-38,820,str(page).zfill(2)+'    /    02',8.5,quiet,True,True)
def section(y,tag,title):
    label(38,y,tag,10,teal,True);label(63,y,title,14,ink,True)

header(1,'Next-session closing prices','Reference close   24 Dec 2026      /      Target close   28 Dec 2026      /      All ten outcomes pending')
kia=one('prospective_trials',code='000270')
box(38,141,519,104,sky)
label(53,161,'KIA   /   000270     •     KRX',9,teal,True)
label(52,195,f"{float(kia['combined_close']):,.0f} KRW",24,ink,True)
label(53,222,'+0.09% from the last close of 111,500 KRW',9.2,teal,True)
box(280,155,1,76,'#B4DCD2')
end=para(297,167,'The market model uses overnight moves in US-traded Toyota and Honda shares. It estimated 111,531 KRW. Positive discussion and news added 68 KRW to the forecast.',241,10.2,15,ink)
assert end<235
section(277,'01','All ten forecasts')
label(38,297,'Each market is ranked by social mentions. Changes use unrounded price estimates.',10,quiet)
def table(market,currency,y):
    dec=2 if currency=='HKD' else 0
    box(38,y,519,23,ink)
    label(46,y+15,market+'   /   '+currency,9,white,True)
    for xp,n in [(255,'Posts'),(296,'News'),(378,'24 Dec'),(470,'Forecast'),(548,'Change')]:
        label(xp,y+15,n,8.8,white,True,True)
    for i,r in enumerate(sorted([r for r in data if r['exchange']==market],key=lambda r:-int(r['mentions']))):
        yy=y+23+i*22
        if r['code']=='000270':box(38,yy,519,22,sky)
        elif i%2==0:box(38,yy,519,22,mist)
        label(46,yy+15,r['code'],9,quiet)
        label(94,yy+15,r['name'],9.4,ink,r['code']=='000270',maxw=125)
        p=float(r['forecast_return'])*100
        for xp,v,b,col in [(255,r['mentions'],False,quiet),(296,r['articles'],False,quiet),
             (378,f"{float(r['reference_close']):,.{dec}f}",False,ink),
             (470,f"{float(r['forecast_close']):,.{dec}f}",True,ink),(548,f'{p:+.2f}%',True,teal if p>=0 else warm)]:
            label(xp,yy+15,v,9.6,col,b,True)
table('KRX','KRW',312)
table('HKEX','HKD',456)
section(624,'02','What went into the forecasts')
end=para(38,646,'The ten-day sample ending 26 December at 17:07 UTC covers 484 social matches and 99 Exa news matches. Each stock has at least two social platforms. A multilingual model scores each item. Social platforms receive equal weight, then social and news each contribute half of the tone score.',517)
assert end<698
box(38,707,519,73,mist)
label(51,727,'All positions withheld',11,ink,True)
end=para(51,745,'The sentiment adjustment is experimental. Forecasts use the text available at issue time. Later matches can change the counts above. Open reports/market_report.html for the prices, support, resistance and source breakdowns.',491,9.7,13.5)
assert end<778
c.showPage()
header(2,'Does sentiment improve the forecast?','Historical replay   /   30 Sep to 24 Dec 2026 for the sentiment test   /   Previously examined dates')
section(153,'01','Direction improved, but price error rose')
end=para(38,175,'We compared forecasts for the same stocks on the same dates. Adding social and news scores gave 14 more correct directions across 404 cases. Average absolute error rose by 0.86 basis points (bp).',518)
assert end<212
group=[r for r in rows('sentiment_comparison') if r['sample']=='one_or_more']
label(38,222,'Forecast inputs',9.3,quiet,True)
label(209,222,'Correct direction',9.3,quiet,True)
label(460,222,'Hits',9.3,quiet,True,True)
label(548,222,'MAE (bp)',9.3,quiet,True,True)
rule(230)
names=['Market only','Market + social','Market + news','Market + both','Sentiment alone']
for i,r in enumerate(group):
    y=231+26*i
    is_both=r['model']=='combined'
    if is_both:box(38,y,519,26,sky)
    label(44,y+17,names[i],9.8,ink,is_both)
    a=float(r['direction_pct'])
    box(209,y+10,133,7,'#DFE8EB')
    box(209,y+10,133*a/100,7,teal if is_both else '#587988')
    label(397,y+17,f'{a:.2f}%',9.8,ink,is_both,True)
    label(460,y+17,r['hits']+'/404',9.8,ink,is_both,True)
    label(548,y+17,f"{float(r['mae_bps']):.2f}",9.8,ink,is_both,True)
rule(363)
label(38,381,'Lower mean absolute error (MAE) is better. One basis point equals 0.01% of the previous close.',9.3,quiet)
section(414,'02','How reliable is the difference?')
label(38,436,'Error reduction with both signals, 95% interval in bp',9.7,quiet,True)
left=204; right=542
x=lambda n:left+(n+3)/6*(right-left)
box(x(0),450,.8,71,'#97AAB2')
for v in [-3,-2,-1,0,1,2,3]:
    label(x(v),535,str(v),8.7,quiet,center=True)
for j,(name,sample) in enumerate([('All 404 cases','one_or_more'),('Fresh US data · 396','fresh_us'),('Extra 24h delay · 381','matched_plus_24h')]):
    row=one('sentiment_comparison',sample=sample,model='combined')
    low,mid,high=[float(row[k]) for k in ('gain_bps_low','gain_bps','gain_bps_high')]
    y=462+j*24
    label(38,y+3,name,9.7,ink)
    box(x(low),y-1.1,x(high)-x(low),2.2,'#6B8792')
    for v in [low,high]:box(x(v)-.5,y-4,1.1,8,'#6B8792')
    c.setFillColor(HexColor(warm));c.circle(x(mid),H-y,4,fill=1,stroke=0)
label(x(-1.6),551,'Higher error',8.7,warm,True,center=True)
label(x(1.6),551,'Lower error',8.7,teal,True,center=True)
end=para(38,572,'Every interval crosses zero. Half the extra direction hits came on 27 November, when the market forecast was flat. The text was collected later, so assumed publication delays cannot prove that these signals were available in real time. Only 36 cases had two social platforms and news.',518,10.1,14)
assert end<625
section(645,'03','Which market model should we use?')
end=para(38,665,'Across 2,400 matched 2026 cases, the candidate got 17 more directions right (61.29% vs 60.58%). Its error rose from 237.76 to 238.00 bp. For Kia, it got 33 of the last 60 directions right, up from 31. We kept the current model and recorded the candidate separately for forward testing.',517,10.1,14)
assert end<710
box(38,722,519,62,ink)
label(51,742,'Forward check    /    10 cases registered before the next open',10.6,white,True)
end=para(51,760,'The next confirmed closes will score each version against the same outcome. VALIDATION.md documents the timing assumptions, block resampling and offline replay.',489,9.6,13,sky)
assert end<783
c.showPage()
c.save()
doc=PdfReader(str(out))
assert len(doc.pages)==2 and "111,599" in doc.pages[0].extract_text() and "404" in doc.pages[1].extract_text()
print(out,out.stat().st_size)
