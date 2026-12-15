import json,re
B='./'
ref=[["No","Статья расходов","План, тенге","Факт, тенге"],["1","Аренда склада","1 200 000","1 180 000"],["2","Оборудование","2 500 000","2 640 000"],["3","Транспорт","320 000","295 500"],["4","Связь и интернет","48 000","48 000"],["5","Обучение сотрудников","150 000","0"],["","Итого","4 218 000","4 163 500"]]
for run in ['ocr-earlier','ocr-current','granite-auto','granite-fine','docling-vlm']:
    md=json.load(open(B+f'runs/{run}.json'))['pages']['ru-table']['markdown']
    got=[[c.strip() for c in r.strip().strip('|').split('|')] for r in md.splitlines() if r.strip().startswith('|') and not re.match(r'^\s*\|[-:| ]+\|\s*$',r)]
    ok=sum(1 for r,rr in zip(got,ref) for c,rc in zip(r,rr) if c.replace('№','No')==rc)
    print(run,ok,len(got))
    if run=='ocr-current': print(md)
