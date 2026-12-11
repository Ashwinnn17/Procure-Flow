"""Conservative closed-corpus topic coverage, independent of RRF ranking.

Only positive policy vocabulary and equipment/procurement aliases are used.
There is no list of forbidden topics or evaluation-question exceptions.
Unknown content terms require abstention; this deliberately trades some recall
for not presenting unrelated company policies as answers.
"""
import re
from .store import POLICIES

# Question framing/function words convey no policy subject. Keep subject words
# such as budget/approval/delivery, even though those occur in other domains too.
FRAMING=set('a an the i we you they it its this that these those our my your their who what which where when why how is are was were be been being do does did can could should would will may must have has had to of for from on in at by with and or if than then before after more any all some about under into as not no own per each please tell explain describe policy policies rule rules company corporate organization organisational organizational come comes affect affects apply applies according regarding happen happens'.split())
ALIASES={
    'computer':'laptop','notebook':'laptop','device':'equipment','kit':'bundle',
    'memory':'ram','graphics':'gpu','disk':'ssd','storage':'ssd',
    'unused':'unassigned','spare':'unassigned','reusing':'reuse',
    'buy':'purchase','buying':'purchase','bought':'purchase','purchasing':'purchase','purchased':'purchase',
    'ordering':'order','ordered':'order',
    'permitted':'allow','allowed':'allow','authorized':'approve','authorize':'approve',
    'authorise':'approve','authorised':'approve','approves':'approve','approved':'approve',
    'employee':'staff','person':'human',
    'shipping':'delivery','arrival':'delivery','arrive':'delivery',
    'costs':'cost','quoted':'quote','amount':'price','amounts':'price',
    'spending':'budget','spend':'budget','money':'budget',
    'include':'inclusive','includes':'inclusive','included':'inclusive',
    'revise':'revision','revised':'revision','revising':'revision',
    'guaranteed':'guarantee',
}


def normalize(word):
    if word in ALIASES: return ALIASES[word]
    if word.endswith('ies'): word=word[:-3]+'y'
    elif word.endswith('s') and not word.endswith('ss'): word=word[:-1]
    return ALIASES.get(word,word)


def content_terms(text):
    return {normalize(w) for w in re.findall(r'[a-z]{2,}',text.lower()) if w not in FRAMING}


VOCABULARY=set().union(*(content_terms(p['title']+' '+p['text']+' '+' '.join(p['tags'])) for p in POLICIES))


def topic_coverage(query):
    terms=content_terms(query)
    unsupported=terms-VOCABULARY
    return {'terms':sorted(terms),'unsupported_terms':sorted(unsupported),
            'passed':bool(terms) and not unsupported}
