import json,re,unicodedata
from collections import Counter
from pathlib import Path
P=Path('pages');R=Path('runs')
def norm(md):
    t=unicodedata.normalize("NFC",md)
    t=re.sub(r"^\s*\|?[-:| ]+\|\s*$"," ",t,flags=re.M)
    t=re.sub(r"[|#*_`]"," ",t).replace("№","No")
    return re.sub(r"\s+"," ",t).strip()
def words(t): return re.findall(r"\w+(?:[.@-]\w+)*",t.lower())
KK=set("әғқңөұүһі")
runs={'ocr':'all-ocr-current','g500f':'all-granite500-fine','g500a':'all-granite500-auto','g2b':'granite2b-coarse'}
D={k:json.load(open(R/(v+'.json'))) for k,v in runs.items()}
for k,d in D.items(): print(k,{x:y for x,y in d.items() if x!='pages'}, list(d['pages']))
for pg in ['kk','dense','kk-small','ru-kk-mix','ru-plain','ru-poor','ru-table','mix','ru-verypoor','blank']:
    ref=norm((P/(pg+'.txt')).read_text()); rw=Counter(words(ref))
    line=[pg]
    for k in ['ocr','g500f','g500a','g2b']:
        if pg not in D[k]['pages']: line.append(k+':NA');continue
        md=D[k]['pages'][pg]['markdown']; hyp=norm(md); hw=Counter(words(hyp))
        hit=sum((rw&hw).values()); tot=sum(rw.values())
        kkw=Counter({w:n for w,n in rw.items() if KK&set(w)})
        kw=sum((kkw&hw).values()); kt=sum(kkw.values())
        rl=Counter(c for c in ref.lower() if c in KK); hl=Counter(c for c in hyp.lower() if c in KK)
        line.append(f"{k}:{hit}/{tot} kk{kw}/{kt} L{sum((rl&hl).values())}/{sum(rl.values())} {D[k]['pages'][pg]['seconds']:.2f}s")
    print(' | '.join(line))
# 2B table cells
def cells(md):
    rows=[r for r in md.splitlines() if r.strip().startswith("|") and not re.match(r"^\s*\|[-:| ]+\|\s*$",r)]
    return [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
ref_rows=[["No","Статья расходов","План, тенге","Факт, тенге"],["1","Аренда склада","1 200 000","1 180 000"],["2","Оборудование","2 500 000","2 640 000"],["3","Транспорт","320 000","295 500"],["4","Связь и интернет","48 000","48 000"],["5","Обучение сотрудников","150 000","0"],["","Итого","4 218 000","4 163 500"]]
for k in D:
    g=cells(D[k]['pages']['ru-table']['markdown'])
    print(k,'cells',sum(1 for r,rr in zip(g,ref_rows) for c,rc in zip(r,rr) if c.replace("№","No")==rc))
print('blank 2b',repr(D['g2b']['pages'].get('blank',{}).get('markdown')))
sec=[v['seconds'] for v in D['g2b']['pages'].values()];print('2b secs',sorted(sec))
for k in ['g500f']:
    print('500 secs',sorted(v['seconds'] for v in D[k]['pages'].values()))
# Kazakh rule
KR=set("әғқңөұүһӘҒҚҢӨҰҮҺ")
print('RULE')
for pg in ['ru-plain','ru-table','ru-poor','ru-verypoor','mix','kk','dense','kk-small','ru-kk-mix','blank']:
    md=D['ocr']['pages'][pg]['markdown'];t=norm(md)
    cyr=[c for c in t if re.match('[а-яёәғқңөұүһіА-ЯЁӘҒҚҢӨҰҮҺІ]',c)]
    kl=[c for c in cyr if c in KR]
    ws=[w for w in re.findall(r"\w+",t) if re.search('[а-яёәғқңөұүһіА-ЯЁӘҒҚҢӨҰҮҺІ]',w,re.I)]
    kw=[w for w in ws if set(w)&KR]
    print(pg,len(cyr),len(kl),'%.2f%%'%(100*len(kl)/max(1,len(cyr))),len(ws),len(kw),'%.1f%%'%(100*len(kw)/max(1,len(ws))), 'PASS' if len(kw)>=3 and len(kw)>=.05*len(ws) else 'no')
# cyrillic i
for k in D:
  for pg,v in D[k]['pages'].items():
    for m in re.finditer(r"\S*і\S*",v['markdown']):
        if k=='ocr': print(pg,m.group())
