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
for sty,size,bold,color,pre,post in [('Normal',11.5,False,'20282D',0,7),('Title',24,True,'000000',0,11),('Heading 1',21,True,'101B20',0,11),('Heading 2',14,True,'1F4248',10,5)]:
    s=doc.styles[sty];s.font.name='Calibri';s.font.size=Pt(size);s.font.color.rgb=RGBColor.from_string(color);s.font.bold=bold
    pf=s.paragraph_format;pf.space_before=Pt(pre);pf.space_after=Pt(post);pf.line_spacing=1.13
    for elm in s._element.xpath('.//w:pBdr'):elm.getparent().remove(elm)
    for el in s._element.xpath('.//w:rFonts'):
        for attr in list(el.attrib):
            if 'theme' in attr.lower():del el.attrib[attr]
footer=sec.footer.paragraphs[0];footer.alignment=Align.RIGHT
def small(p,s):
    r=p.add_run(s);r.font.name='Calibri';r.font.size=Pt(9.5);r.font.color.rgb=RGBColor.from_string('4D6269')
small(footer,'Market Lens     /     27 December 2026                                     Testing and validation     /     ')
fld=OxmlElement('w:fldSimple');fld.set(qn('w:instr'),'PAGE');footer._p.append(fld)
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
doc.add_paragraph('Market Lens testing and validation results','Title')
p('The project predicts the next trading day’s closing price for five Hong Kong stocks and five South Korean stocks. This report covers the tests completed by 27 December 2026.')
p('The market model got 370 of 600 directions right in the latest historical test. Adding sentiment improved direction accuracy in a separate, smaller study. It also increased the average price error slightly. The results do not yet show that sentiment improves live forecasts.','Main finding.')
sub('What the tests found')
table(['Test','Result','What it means'],[
['Software checks','122 of 122 passed','The tested functions worked as expected.'],
['Text classification','23 of 24 correct','The selected model usually read the tone of the short examples correctly.'],
['Market forecasts','61.67% correct','Using overnight market data improved on 45.00% at the previous close.'],
['Alternative models','17 more correct out of 2,400','The candidate predicted more directions correctly but had slightly larger errors.'],
['Adding sentiment','245 to 259 correct out of 404','The gain came from historical text collected after the events.'],
['Forward test','10 pending','The 28 December closes were still in the future when this report was prepared.']],[1.64,1.58,3.37],(0,1,2))
sub('How to read the numbers')
p('One case is one stock on one target date. Accuracy counts a direction as correct only when the forecast and the actual price both went up, both went down or both stayed flat. A correct direction can still miss the price by a large amount.')
p('Mean absolute error (MAE) is the average distance between the forecast and the actual close. Lower is better. To compare different currencies, we divide each error by the previous close and multiply by 10,000. The result is in basis points (bp). An error of 1% equals 100 bp.')
p('The studies use different numbers of cases. Each comparison uses matching stocks and dates. The 404 sentiment cases come from the 600 recent cases, which are part of the 2,400 market comparisons.')
note('The figures come from the saved Market Lens reports. The final page lists the software tests and the commands for repeating the analysis.')

page('Data and language checks')
p('The ten-day sample ended on 26 December 2026 at 17:07 UTC. Apify collected public discussions. Exa supplied news. Every stock had posts from at least two platforms and at least one news match.')
sub('Which posts counted')
p('We matched company names, ticker codes, aliases and cashtags. We removed 72 repeated texts from 1,045 accumulated records. Of the rest, 485 needed review and 488 had an explicit match. Four matches had aged out, leaving 484. One post can count for several companies.')
table(['Market','Social platforms and matches','Posts','News'],[
['Hong Kong','Moomoo 53, LIHKG 3, Telegram 31',87,49],
['South Korea','Naver 168, Daum 153, Telegram 76',397,50],
['Total','All ten stocks',484,99]],[1.35,3.65,.8,.79],(0,1),(3,))
p('Of 100 news matches, one fell outside the shared time window. Likes were available for 350 post matches and views for 438. Missing counts stayed unknown. Telegram channel subscribers and forwarded messages do not measure individual followers or repost totals.')
p('A separate Mastodon sample had follower and repost counts for 140 matches. Of these, 25 had a repost and 25 came from accounts marked as automated. We excluded this sample from the forecasts.')
sub('How the text model was tested')
p('We wrote six examples per language and gave each a positive, neutral or negative label. We compared two multilingual models against the same labels. For DistilBERT, we combined its two positive categories and its two negative categories.')
body=[]
for lang in ['English','Korean','Chinese','Cantonese','Overall']:
    a=[]
    for model in ['xlm','distil']:
        rows=[r for r in data('sentiment_checks') if r['model']==model and (lang=='Overall' or r['language']==lang)]
        hit=sum(r['correct']=='True' for r in rows)
        a.append(f'{hit} of {len(rows)} ({hit/len(rows):.2%})')
    body.append([lang]+a)
table(['Examples','XLM-R','DistilBERT'],body,[1.7,2.4,2.5],bold=(5,))
p('We chose XLM-R. It missed an English example about buying undervalued shares. These short examples are a limited check. Real discussions can contain sarcasm, slang and unrelated product comments.')
note('Source files include preprocessing_coverage.csv, source_coverage.csv, public_supplement.csv and sentiment_checks.csv.')

page('How the price forecasts were tested')
p('We used the official trading calendar for each exchange. The target was the next regular close, even if a weekend or holiday intervened. We reserved the last 240 sessions per stock for four consecutive blocks of 60. The first three were validation blocks. The last was the final historical comparison.')
sub('How we kept future information out')
p('For each forecast, we trained on earlier prices whose outcomes were already available. We recalculated the averages and scales used by the model from the training rows alone. An earlier test outcome could enter a later fit only after the closing price became available. We never shuffled the dates.')
p('The first Ridge model learned from up to two years of price history, with at least 60 completed examples. Ridge is a regression method that limits how strongly any input can affect the forecast. The second model waited until 30 minutes before the next local open. It used at least 90 examples and could include a completed US session.')
p('We allowed 15 minutes after a local close and 30 minutes after a US close. Without fresh overseas data, historical forecasts carried the last price forward. Ten of the last 600 cases used that rule. The pre-open model had access to later information than the first model.')
sub('Results for each block')
p('Each row below covers 300 cases. The first two percentages compare direction accuracy. The last three columns compare average error in bp. The pre-open result includes the automaker model for Kia.')
periods=['validation_1','validation_2','validation_3','test']
blabel=['Check 1','Check 2','Check 3','Final']
body=[]
for ex in ['HKEX','KRX']:
    for i,per in enumerate(periods):
        r=get('selected_summary',period=per,exchange=ex)
        dt=lambda k:datetime.fromisoformat(r[k]).strftime('%d %b').lstrip('0')
        body.append([ex+' '+blabel[i],dt('first_target')+' to '+dt('last_target'),pct(r['original_direction_pct']),pct(r['preopen_direction_pct']),f(r['no_change_mae_bps']),f(r['original_mae_bps']),f(r['preopen_mae_bps'])])
table(['Market and block','2026 dates','At close','Pre-open','Flat error','Close error','Pre-open error'],body,[1.24,1.47,.75,.82,.74,.75,.84],(0,1),(4,8),9.5)
p('The flat forecast repeats the last close. It is a useful price benchmark even though it can only get the direction right when the price is unchanged. The dates differ because the two exchanges observe different holidays.')
note('The original pre-open model also scored 59.11% on 2,399 cases in 2024. Error was 164.21 bp versus 176.23 bp for no change. See preopen_summary.csv and selected_summary.csv.')

page('Results for each stock')
p('The last block ran from 30 September to 24 December 2026. We scored 60 sessions per stock. Hong Kong and South Korea each contributed 300 cases across a combined 62 distinct dates.')
table(['Forecast for the same 600 cases','Correct','Accuracy','MAE in bp'],[
['Last close repeated','5','0.83%','236.94'],['Price model at the local close','270','45.00%','248.18'],['Original pre-open model','365','60.83%','218.74'],['Pre-open model with Kia adjustment','370','61.67%','215.94']],[3.32,.96,1.14,1.17],bold=(4,))
sub('How far the forecasts missed')
p('The first five stocks use Hong Kong dollars (HKD). The last five use Korean won (KRW). The error columns below show the average miss in those currencies. The direction counts refer to the selected pre-open model without sentiment.')
body=[]
for code in codes:
    r=get('preopen_metrics',period='test',code=code)
    hits,mae=r['preopen_hits'],r['preopen_mae']
    if code=='000270':
        a=get('automaker_metrics',period='test',code=code); hits,mae=a['auto_hits'],a['auto_mae_krw']
    assert float(mae)<float(r['no_change_mae'])
    body.append([names[code],code,str(hits)+'/60',pct(100*int(hits)/60),f(r['no_change_mae']),f(r['original_mae']),f(mae)])
table(['Company','Ticker','Correct','Accuracy','Flat error','Close error','Pre-open error'],body,[1.6,.74,.69,.83,.89,.9,.98],(0,1),sz=9.6)
p('Hong Kong had 197 correct calls (65.67%) and South Korea had 173 (57.67%). The selected market model missed by less than the flat forecast for all ten stocks on average. The price model at the local close did worse than a flat forecast overall.')
sub('How much the results varied')
p('We drew groups of five consecutive dates 2,000 times to form repeated samples, keeping stocks on each date together. The middle 95% of results gave 56.41% to 66.72% accuracy. Error fell by 7.30 to 34.51 bp versus no change. For South Korea alone the range ran from a 6.98 bp increase to a 44.94 bp reduction.')
note('The test dates had already been examined during data corrections and model development. The ranges describe these dates and cannot guarantee future accuracy. See final_test.csv, preopen_metrics.csv and automaker_metrics.csv.')

page('Why Kia uses a different model')
p('The original Korean model used the Korean market fund and a semiconductor fund. We tested whether overnight trading in Toyota and Honda gave a more useful signal for the two carmakers. Both versions used the same local prices, dates and forecast deadline.')
sub('What changed in the test')
p('We kept the Korean market fund and replaced the semiconductor input with the average daily and intraday moves of Toyota and Honda shares traded in the US. We also capped the training returns at 4% in either direction, increased the Ridge penalty from 30 to 100 and multiplied each forecast return by 0.65.')
p('These changes were tested together. The results cannot isolate how much Toyota and Honda contributed on their own. We used 2024 for development and the second half of 2025 to help decide which version to keep. When peer quotes were missing, the historical test used the original forecast.')
sub('All seven comparisons for each carmaker')
body=[]
for code in ['000270','005380']:
    for label,per in zip(['2023','2024','Jul to Dec 2025','2026 check 1','2026 check 2','2026 check 3','2026 final'],['2023 earlier check','2024 development','2025 H2 holdout']+periods):
        r=get('automaker_metrics',period=per,code=code)
        body.append([names[code].split()[0],label,r['n'],pct(r['baseline_direction_pct']),pct(r['auto_direction_pct']),f(r['baseline_mae_bps']),f(r['auto_mae_bps'])])
table(['Stock','Period','Cases','Original correct','Peer correct','Original bp','Peer bp'],body,[.92,1.36,.61,.95,.9,.95,.9],(0,1),(7,14),9.7)
p('The peer version got 31 of 60 directions right for Kia, up from 26. The average miss fell from 2,326.16 to 2,040.38 KRW. The 95% range for the direction gain was −3.33 to +21.67 percentage points, so the improvement remains uncertain.','Kia.')
p('We kept the original version. The peer version got one more direction right in the final block, but its price error rose from 234.29 to 242.67 bp.','Hyundai.')

page('Testing other market models')
p('We compared seven ways to predict returns and a simple forecast of no change. We used market history starting in 2022 and retrained each model at the beginning of each month. Each fit used the previous two years of available outcomes, with at least 90 usable rows.')
sub('What each model could use')
p('The smaller Ridge model used local prices, overseas funds and related shares. The expanded models added short and longer price trends, trading volume, volatility, daily price ranges, the Hang Seng or KOSPI index, currency changes, oil prices and industry funds. We delayed daily currency and oil values by 36 hours.')
p('Ridge limits the size of model weights. Logistic regression estimates the chance of each direction. Random forest averages decision trees. XGBoost and LightGBM build trees that correct earlier errors. The blend gave half the weight to smaller Ridge and divided the rest equally across the five alternatives.')
sub('Results across four periods')
p('Each cell gives direction accuracy followed by the average error in bp. The first column of results covers 2,424 cases. The two halves of 2025 cover 1,190 and 1,250. The 2026 comparison runs through 24 December and covers 2,420.')
body=[]
for label,model in [('No change','unchanged'),('Smaller Ridge','anchor'),('Expanded Ridge','ridge'),('Logistic model','logistic'),('Random forest','forest'),('XGBoost','xgboost'),('LightGBM','lightgbm'),('Blend','ensemble'),('Selected by stock','selected')]:
    body.append([label]+[pair(get('model_benchmark',period=x,model=model,code='All'),'direction_pct','mae_bps') for x in ['2024 selection','2025 H1 check','2025 H2 check','2026 replay']])
table(['Model','2024','Jan to Jun 2025','Jul to Dec 2025','2026'],body,[1.39,1.3,1.3,1.3,1.3],bold=(9,),sz=9.35)
sub('How we chose the candidate')
p('Using 2024 only, we required at least 120 cases, at least 1% lower error than smaller Ridge and no fewer correct directions. Only HSBC switched to the blend. The other nine stocks kept smaller Ridge. We then applied this choice to later dates.')
p('The selected models beat the smaller monthly Ridge on direction in 2026, but their average error was higher. The next comparison uses only dates shared with the existing daily model.')
note('See model_benchmark.csv for all stock and period combinations. The individual predictions are in benchmark_predictions.csv.gz.')

page('Where the market model made mistakes')
p('We matched 240 forecasts per company from the existing daily model and the new monthly candidate. This removes 20 of the 2,420 monthly cases that were outside the daily comparison. Both models exclude sentiment.')
body=[]
for code in codes+['All']:
    a,b=[get('common_dates',window='2026 common',code=code,model=m) for m in ['preopen_return','selected']]
    body.append([names.get(code,'All stocks'),a['correct'],b['correct'],pct(a['direction_pct']),pct(b['direction_pct']),f(a['mae_bps']),f(b['mae_bps'])])
table(['Company','Daily hits','New hits','Daily correct','New correct','Daily bp','New bp'],body,[1.52,.72,.72,.96,.94,.87,.86],bold=(11,),sz=9.8)
p('The candidate got 17 more directions right, but average error rose by 0.24 bp. On the last 600 cases both models got 370 right. Error moved from 215.94 to 215.85 bp. Kia improved from 31 to 33 correct out of 60, with error rising from 201.35 to 201.41 bp. We kept the existing forecasts and saved the candidate separately.')
sub('When errors were largest')
p('We grouped the daily forecasts by condition. The last column shows the error on all cases outside that condition. The same forecast can belong to several groups.')
body=[]
for lbl,k in [('Daily volatility of 3% or more','high_volatility'),('Unusually high trading volume','volume_spike'),('Index moved at least 2%','market_shock'),('Stock moved at least 4%','large_stock_move'),('Reported earnings window','eps_window'),('No fresh US inputs','us_holiday_or_missing')]:
    a,b=[get('failure_analysis',code='All',segment=z) for z in [k,'outside_'+k]]
    body.append([lbl,a['n'],pct(a['direction_pct']),f(a['mae_bps']),f(b['mae_bps'])])
table(['Condition','Cases','Correct','Error in bp','Other cases in bp'],body,[2.47,.72,.88,1.06,1.46],sz=10)
p('The model often got the direction right on big moves but missed their size. It predicted a flat close in 50 cases without fresh US inputs. Only one was flat. We used target-day moves and incomplete earnings dates to explain errors after the fact, never to make the prediction.')
note('Volume spikes exceeded the prior 20 sessions’ average log volume by at least two standard deviations. See common_dates.csv, failure_analysis.csv and largest_errors.csv.')

page('How sentiment changed the forecast')
p('We held the market forecast fixed and changed only the text input. Of the 600 recent cases, 404 across 62 dates had a social source and news. We tested all five versions on those same cases. The live estimate requires two social platforms plus news.')
sub('How we rebuilt the historical sample')
p('We combined earlier public Telegram posts, the Apify sample and Exa headlines. Fifty searches covered five 18-day windows per stock. After matching and removing duplicates, the study contained 685 social matches and 467 news matches. These overlap with the recent sample.')
p('We looked back ten days from each forecast cutoff. We assumed that a post was available one hour after publication and a headline after 36 hours. We collected the text later, so we cannot know which items a live search would have returned. We left out later engagement counts.')
sub('How the forecast used each score')
p('XLM-R subtracts the chance of negative tone from the chance of positive tone. We averaged the posts on each platform and gave platforms equal weight. We then averaged social tone and news tone. A stock with no usable text stayed out of this comparison.')
p('We multiplied tone by one quarter of the stock’s daily volatility over the previous 20 sessions. We added that amount to the forecast return and converted the result to a closing price. The one-quarter weight was a trial setting. The sentiment-only version removed the market return but kept the same volatility scale.')
body=[]
for label,m in [('Market only','market'),('Market plus social posts','social'),('Market plus news','news'),('Market plus both','combined'),('Sentiment alone','text_only')]:
    r=get('sentiment_comparison',sample='one_or_more',model=m)
    body.append([label,r['hits']+'/404',pct(r['direction_pct']),f(r['mae_bps']),f(r['rmse_bps'])])
table(['Inputs','Correct','Accuracy','MAE in bp','RMSE in bp'],body,[2.26,.97,1.04,1.11,1.21],bold=(4,))
p('With both signals, accuracy rose by 3.47 percentage points and average error rose by 0.86 bp. Social posts alone matched the combined direction count with a slightly smaller price error. The market alone had the lowest error.')
note('Root mean square error (RMSE) gives larger misses more weight. Lower is better. The study used headlines for the historical news score. The issued forecasts could also use available news excerpts.')

page('How reliable the sentiment result was')
p('Each row compares market data alone with the same forecast after adding social posts and news. The number of cases depends on available text. A lower number in the last column than in the preceding one means the price estimate improved.')
body=[]
for code in codes:
    a,b=[get('sentiment_by_stock',code=code,model=m) for m in ['market','combined']]
    body.append([names[code],a['n'],a['hits']+' to '+b['hits'],pct(a['direction_pct']),pct(b['direction_pct']),f(a['mae_bps']),f(b['mae_bps'])])
table(['Company','Cases','Correct calls','Market only','With text','Market bp','Text added bp'],body,[1.56,.62,.96,.86,.8,.85,.94],sz=9.7)
p('Kia gained four correct directions in 57 cases, but price error increased by 1.13 bp. The 95% range for its direction gain was −3.51 to +17.54 percentage points. That range includes both a loss and a gain.')
sub('What happened when the assumptions changed')
p('For all 404 cases, the 95% range for the direction gain was +0.24 to +7.27 percentage points. Price error could rise by 2.32 bp or fall by 0.77 bp. These estimates use the five-date resampling method. They do not adjust for trying multiple comparisons.')
p('On 27 November, eight market forecasts were flat. Text added seven correct calls that day. Removing it left 396 cases. Accuracy rose from 61.87% to 63.64%, but the gain range now included zero. Error rose from 214.38 to 215.47 bp.','Fresh US data.')
p('Only 36 cases across six dates met the live source rule. Correct calls rose from 26 to 28. Error fell from 173.08 to 172.44 bp. Six dates are too few for a reliable conclusion.','Two social platforms plus news.')
p('On 381 shared cases, delaying all text by another day changed error from 217.34 to 217.22 bp. Market data alone scored 216.74 bp. In 268 of 1,000 trials, shifting each stock’s tone scores to other dates produced error as low as or lower than the real sequence.','Timing checks.')
note('See sentiment_by_stock.csv, sentiment_comparison.csv, sentiment_trials.csv and sentiment_placebo.csv.')

page('Forecasts awaiting actual closing prices')
p('We saved ten forecasts before the 28 December 2026 market openings. The reference prices are the 24 December regular closes. All ten outcomes were pending on 27 December. Each row shows the two price estimates generated from the same market information.')
body=[]
for code in codes:
    r=get('prospective_trials',code=code)
    assert r['status']=='pending'
    fmt=lambda k:format(float(r[k]),',.2f' if len(code)==5 else ',.0f')
    body.append([names[code],'HKD' if len(code)==5 else 'KRW',fmt('reference_close'),fmt('market_close'),fmt('combined_close'),get('market_overview',code=code)['direction']])
table(['Company','Unit','Last close','Market only','With text','Direction'],body,[1.58,.66,1.07,1.18,1.14,.96],(0,1),sz=10)
p('Kia’s market estimate was 111,531 KRW. Positive tone added about 68 KRW, bringing the prediction to 111,599 KRW. This is a change of about 0.09% from the regular close. No position was opened for any stock.')
sub('Could the model learn the weight of sentiment')
p('In a separate historical test we trained Ridge to predict the part of each return the market model missed. We divided past errors by volatility and used social and news scores as inputs. The first fit required 90 settled cases over 20 earlier dates. We excluded outcomes from the same target day.')
body=[]
for label,m in [('Market only','market'),('Fixed adjustment','combined'),('Learned adjustment','learned')]:
    r=get('sentiment_comparison',sample='rolling_fit',model=m)
    body.append([label,r['hits']+'/'+r['n'],pct(r['direction_pct']),f(r['mae_bps'])])
table(['Method on 42 dates','Correct','Accuracy','MAE in bp'],body,[2.6,1.2,1.4,1.39])
p('The learned adjustment reduced accuracy and increased error, so it remains experimental. These 302 cases exclude the early dates needed to train it.')
note('Prices are rounded for display. The original values are in prospective_trials.csv. The alternative market forecasts are in shadow_tracking.csv.')

page('Price checks and forward validation')
sub('Checking prices against other sources')
p('The two-year price file contained 4,890 daily records. Each Hong Kong stock had 492 sessions and each Korean stock had 486. We matched dates to the local exchange calendar and checked prices, volume, dividends and stock splits.')
table(['Price check','Hong Kong','South Korea'],[
['Daily records','2,460','2,430'],['Replacement records','29','24'],['Volume replacements','0','5'],['Confirmed price corrections','0','14'],['Remaining differences between feeds','0','324'],['Dividend events','12','28'],['Stock splits','0','0']],[3.6,1.45,1.54])
p('Two Korean feeds disagreed on 338 closes. We corrected 14 after finding independent evidence for the closing price and matching the other daily values. We confirmed the regular close for all 324 remaining differences and for all 300 Korean cases in the last block.')
p('On 24 December, Kia closed at 111,500 KRW in the regular session. The 111,900 KRW quote came from later trading. The same distinction explained differences for Hyundai and NAVER. The reasons for the Samsung and SK hynix feed differences remain uncertain.')
p('Five unusually low volume records on 10 June 2026 produced two invalid predictions in the first run. After checking the prices against Naver and correcting the volume, all 2,400 price forecasts scored without invalid or extreme returns. The corrected results reuse dates we had already inspected.')
sub('How pending forecasts will be scored')
p('The first recorded text arrived after the latest completed close. The original model that requires text observed by each historical close therefore had zero eligible training outcomes. We left that score blank. The historical reconstruction answers a different question using assumed publication delays.')
p('The forward test preserves the market forecast, social adjustment, news adjustment, combined adjustment, sentiment alone and an engagement-weighted version. Every text item had to be observed by the saved cutoff. We registered the cases at least 30 minutes before the open.')
p('After new verified prices are loaded, the program matches each result by market, ticker and session. It waits until 15 minutes after the regular close, excludes stock splits and compares all versions against the same price. More than one session is needed to judge a lasting improvement.')
note('See price_coverage.csv, price_audit.csv, krx_confirmation.csv, feature_coverage.csv and prospective_metrics.csv.')

page('Software tests and reproducibility')
p('The test runner executed 122 automated tests across 17 files. All passed, with no failures or skips. The dependency check also passed. These checks show that the software behaved as expected in the tested cases. Forecast quality is measured separately.')
groups=[
('Setup and dashboard','setup reports','Asset codes, both exchange views, sorting and report totals'),
('Collection and refresh','collect social news refresh','Source matching, date limits, credit checks and cache reuse'),
('Prices and corrections','audit prices','Price checks, trading sessions and corrections'),
('Text and features','prepare sentiment engineering','Repeated posts, scores, timestamps and next-day targets'),
('Forecasts and scoring','forecast evaluate','Training dates, saved forecasts and error calculations'),
('Overnight models','preopen automakers','US timing, peer prices and comparison rules'),
('Position rules','signals','When to withhold a position and how to handle missing data'),
('Model study','study','Input delays, model choice, matched outcomes and pending cases')]
body=[]
for title,modules,explain in groups:
    v=sum(counts[k] for k in modules.split())
    body.append([title,str(v)+' of '+str(v),explain])
assert sum(int(row[1].split()[0]) for row in body)==122
table(['Test group','Passed','What the tests checked'],body,[1.94,.91,3.74],(0,2),sz=10.3)
sub('Independent replay')
p('We installed the pinned packages in a fresh Python 3.12 environment and tested the extracted review ZIP. All 122 tests passed there too. With network connections blocked, the study reproduced all 11 checked comparison and tracking tables. The seven earlier forecast files stayed unchanged.')
p('The standalone report displayed all ten prices and all eight comparison options. The dashboard also showed Kia’s price and switched between exchanges. We checked the archive for the configured API keys and found neither key.')
sub('How to repeat the checks')
p('Extract the review ZIP and follow the Windows setup in README.md. From the project folder, activate the Python environment and run each command below. The study uses the included numeric inputs. Recollecting posts or scoring raw text requires separate source access and model files.')
for cmd in ['python -m pip check','python -m pytest -q','python -m sentiment_agent.study replay']:
    a=doc.add_paragraph();a.paragraph_format.space_after=Pt(2)
    r=a.add_run(cmd);r.font.name='Consolas';r.font.size=Pt(10.5)
note('Open reports/market_report.html to inspect the forecasts offline. VALIDATION.md explains the calculations and ASSESSMENT.md lists the data sources and collection methods.')
out=Path('output/Market-Lens-Testing-and-Validation.docx')
doc.save(out)
print(out.resolve(),out.stat().st_size)
