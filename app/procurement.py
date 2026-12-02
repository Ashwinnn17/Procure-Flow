"""Deterministic policy and allocation engine; no model-generated prices or totals."""
from collections import defaultdict
from copy import deepcopy
import re
from .store import APPROVED_SUPPLIERS, POLICIES

def retrieve(query, limit=4):
    words = set(re.findall(r'[a-z]+', query.lower())) - {'the','a','is','for','to','we','can','what','our','of'}
    scored = []
    for p in POLICIES:
        tokens = set(re.findall(r'[a-z]+', (' '.join(p['tags'])+' '+p['title']+' '+p['text']).lower()))
        score = len(words & tokens)
        if score:
            scored.append((score, p))
    return [p for _,p in sorted(scored,key=lambda x:(-x[0],x[1]['id']))[:limit]]

def normalize(items):
    counts = defaultdict(int)
    for item in items:
        counts[(item['category'],item.get('role','general'))] += item['quantity']
    if any(n > 100 for n in counts.values()):
        raise ValueError('Maximum quantity is 100 per category and role.')
    return [dict(category=c,role=r,quantity=n) for (c,r),n in sorted(counts.items(), key=lambda x:({'designer':0,'developer':1,'general':2}[x[0][1]],x[0][0]))]

def eligible(p, item):
    if p['category'] != item['category']:
        return False
    if p['category'] != 'laptop':
        return True
    ram,ssd,gpu = {'general':(8,256,False),'developer':(16,512,False),'designer':(32,512,True)}[item['role']]
    return p['ram'] >= ram and p['ssd'] >= ssd and (not gpu or p['gpu'])

def quote(items, budget, max_days, products, department_remaining):
    products = deepcopy(products)
    lines, blockers = [], []
    items = normalize(items)
    for item in items:
        needed = item['quantity']
        candidates = sorted([p for p in products if eligible(p,item)],key=lambda p:(p['price'],p['id']))
        for source in ['internal','stock']:
            for p in candidates:
                if not needed:
                    break
                if source == 'stock' and (p['supplier'] not in APPROVED_SUPPLIERS or (max_days is not None and p['lead_days'] > max_days)):
                    continue
                qty = min(needed,p[source])
                if qty:
                    price = 0 if source == 'internal' else p['price']
                    lines.append(dict(product_id=p['id'],name=p['name'],category=p['category'],role=item['role'],source=source,
                                      quantity=qty,unit_price=price,total=qty*price,supplier=p['supplier'],
                                      lead_days=0 if source=='internal' else p['lead_days']))
                    p[source] -= qty
                    needed -= qty
        if needed:
            blockers.append(f"Insufficient eligible stock: {needed} more {item['role']} {item['category']}(s) needed.")
    total = sum(x['total'] for x in lines)
    if not items:
        blockers.append('Specify equipment and quantity, or an onboarding team size.')
    if budget is None:
        blockers.append('Specify a total request budget in INR (zero is allowed for inventory-only requests).')
    elif total > budget:
        blockers.append(f'Estimated cost INR {total:,} exceeds request budget INR {budget:,}.')
    if total > department_remaining:
        blockers.append(f'Estimated cost exceeds department funds of INR {department_remaining:,}.')
    return dict(items=items,lines=lines,total=total,budget=budget,max_days=max_days,department_remaining=department_remaining,
                blockers=blockers,ready=not blockers,citations=[p for p in POLICIES if p['id'] in ['POL-001','POL-002','POL-003','POL-004','POL-005','POL-007']])
