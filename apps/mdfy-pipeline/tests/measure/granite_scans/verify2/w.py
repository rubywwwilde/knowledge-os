import json,re
R='runs/'
a=json.load(open(R+'all-granite500-fine.json'))['pages'];b=json.load(open(R+'granite2b-coarse.json'))['pages'];o=json.load(open(R+'all-ocr-current.json'))['pages']
for p in a: print(p,a[p]['seconds'],b[p]['seconds'],round(b[p]['seconds']/a[p]['seconds'],2))
print(sum(b[p]['seconds'] for p in a)/sum(a[p]['seconds'] for p in a))
print(5581443056/2**20,3643342848/2**20)
for k,v in o.items():
    print(k,re.findall(r"\S*[іІ]\S*",v['markdown']))
for k,v in o.items():
    print(k,'lat-i in ref', re.findall(r"\S*[іІ]\S*",open('pages/'+k+'.txt').read()))
