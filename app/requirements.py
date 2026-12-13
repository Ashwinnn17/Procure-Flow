"""User-origin context and conservative evidence checks before proposal writes.

This is not an alternative model. Unsupported or ungrounded interpretations ask
for clarification; numbers in prices, dates and assistant examples are not counts.
"""
import re
from collections import Counter
from decimal import Decimal
from .models import Intent

ALIASES = r'laptops?|monitors?|keyboards?|mice|mouse|docking stations?|docks?'
SMALL = dict(zip('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split(), range(20)))
TENS = dict(zip('twenty thirty forty fifty sixty seventy eighty ninety'.split(), range(20,100,10)))


def numbers(text):
    text=text.lower().replace(',','')
    text=re.sub(r'\bone hundred\b','100',text)
    text=re.sub(r'\b('+'|'.join(TENS)+r')(?:[- ]('+'|'.join(list(SMALL)[1:10])+r'))?\b',
                lambda m:str(TENS[m[1]]+SMALL.get(m[2],0)),text)
    return re.sub(r'\b('+'|'.join(SMALL)+r')\b',lambda m:str(SMALL[m[0]]),text)


def category(word):
    if word.startswith('dock'): return 'dock'
    return 'mouse' if word in ('mouse','mice') else word.rstrip('s')


def user_context(message, context=None):
    """Accept new user-only context and safely read the old flattened envelope.

    Assistant blocks (including multiline examples) are discarded entirely.
    Stored request intent, not conversation text, remains authoritative on revisions.
    """
    history=list(context or [])
    if message.startswith('Clarification context:\n') and '\nLatest user reply: ' in message:
        prior,message=message[len('Clarification context:\n'):].rsplit('\nLatest user reply: ',1)
        for match in re.finditer(r'(?:^|\n)(user|assistant): ([\s\S]*?)(?=\n(?:user|assistant): |\Z)',prior):
            if match[1]=='user': history.append(match[2])
    return message,history[-6:]


def categories(text):
    return {category(m[0]) for m in re.finditer(r'\b(?:'+ALIASES+r')\b',text)}


def explicit_counts(text):
    counts=Counter()
    for m in re.finditer(r'\b(\d+)\s+(?:(?:new|general|developer|designer|staff)\s+)*('+ALIASES+r')\b',text):
        counts[category(m[2])]+=int(m[1])
    for m in re.finditer(r'\b('+ALIASES+r')\s+(?:quantity\s+)?(?:to|of|is|=|:)\s*(\d+)\b',text):
        counts[category(m[1])]=int(m[2])
    if re.search(r'\b(onboard|onboarding|equip)\b',text):
        people=re.findall(r'\b(\d+)\s+(?:developers?|designers?|interns?|employees?)\b',text)
        if people:
            for cat in ['laptop','monitor','keyboard','mouse']: counts[cat]=sum(map(int,people))
    return counts


def duration(text):
    return re.search(r'\b(?:within|in|max(?:imum)?(?: of)?)\s+(\d+)\s+(?:calendar[- ]?)?days?\b',text)


def budget_value(text):
    pattern=r'(?:₹|\b(?:inr|rs\.?|budget(?:\s+(?:to|of|is))?|under|within|cap(?:\s+(?:of|is))?)\s*)(\d+(?:\.\d+)?)\s*(lakh|lakhs|lac|k|thousand)?'
    matches=[m for m in re.finditer(pattern,text) if not re.match(r'\s*(?:calendar[- ]?)?days?\b',text[m.end():])]
    if not matches: matches=list(re.finditer(r'\b(\d+(?:\.\d+)?)\s*(lakh|lakhs|lac|k|thousand)\b',text))
    if not matches: return None
    match=matches[-1]
    multiplier={'lakh':100000,'lakhs':100000,'lac':100000,'k':1000,'thousand':1000}.get(match[2],1)
    return int(Decimal(match[1])*multiplier)


def absolute_date(text):
    return re.search(r'\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|today|tonight|yesterday|next\s+(?:week|month)|(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d+|\d+\s+(?:january|february|march|april|may|june|july|august|september|october|november|december))\b|\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b',text)


def validate_requirements(intent, message, current=None, context=None):
    if intent.action!='purchase': return intent
    latest,history=user_context(message,context)
    turns=[numbers(t) for t in ([] if current else history)+[latest]]
    def clarify(question): return Intent(action='clarify',question=question)
    unresolved_date=False
    expected_days=(current or {}).get('max_days')
    expected_budget=(current or {}).get('budget')
    for turn in turns:
        if duration(turn):
            unresolved_date=False
            expected_days=int(duration(turn)[1])
        amount=budget_value(turn)
        if amount is not None: expected_budget=amount
        if absolute_date(turn): unresolved_date=True
    if unresolved_date:
        return clarify('Specify the delivery limit as a number of calendar days; an absolute date cannot be applied safely.')
    old=(current or {}).get('items',[])
    counts=Counter()
    for item in old: counts[item['category']]+=item['quantity']
    candidates=set(counts)
    for turn in turns:
        named=categories(turn)
        candidates.update(named)
        explicit=explicit_counts(turn)
        for cat in list(explicit):
            matching=[i for i in old if i['category']==cat]
            if len(matching)>1:
                roles={m[2]:int(m[1]) for m in re.finditer(r'\b(\d+)\s+(developer|designer|general)\s+('+ALIASES+r')\b',turn) if category(m[3])==cat}
                if not roles:
                    return clarify('Specify the role and new quantity for each affected equipment line.')
                explicit[cat]=sum(roles.pop(i['role'],i['quantity']) for i in matching)+sum(roles.values())
        generic=re.search(r'\bquantity\s+(?:(?:to|of|is)\s+)?(\d+)\b|\b(\d+)\s+(?:of them|of those|units|each)\b',turn)
        if generic and not explicit:
            targets=named or candidates
            # Two roles of the same category are also two possible revision targets.
            matching=[i for i in old if i['category'] in targets]
            if len(targets)!=1 or len(matching)>1:
                return clarify('Which equipment and role should have that quantity? Specify the new total for each affected line.')
            explicit[next(iter(targets))]=int(generic[1] or generic[2])
        # Preserve unaffected lines; explicit totals replace, never add implicitly.
        for cat,qty in explicit.items(): counts[cat]=qty
    actual=Counter()
    for item in intent.items: actual[item.category]+=item.quantity
    if not actual or not counts or actual!=counts or not candidates.issubset(counts):
        return clarify('Specify a quantity for each equipment type. I cannot infer missing counts or change quantities without explicit requirements.')
    if intent.budget!=expected_budget:
        return clarify('Please confirm the total budget in INR; I cannot infer or change a budget without an explicit amount.')
    if intent.max_days!=expected_days:
        return clarify('Please confirm the delivery limit in calendar days; the proposed interpretation changed a constraint.')
    return intent
