"""A second look at a sentence that `where.py` would call harmless.

`where.py` knows families of sentences that say nothing about where one lives: pay, law, perks,
the company about itself. On 31 Dec 2026 a fresh reviewer wrote 1,400 sentences to get past it, and
546 that can shut somebody out or let him in were taken for harmless: "This is not a remote job.",
"We can only run payroll in Ohio.", "Based in Tucson" (a town of no list). So the question is asked
once more, the other way round: does the sentence speak of a home, of an office, of who may apply?
Then a person reads it, unless it plainly speaks of something else.

It brings up about 4 in 100 of the real sentences that were called harmless. Nobody has to be right
here, only awake. Our own words in all examples, as everywhere.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from jobpipe.geo import US_STATES

_X = re.VERBOSE | re.IGNORECASE
_CODE = rf"(?-i:(?:{'|'.join(sorted({*US_STATES, 'DC'}))}))"
_NAME = r"(?-i:[A-Z][\w'’-]+)"
_OFFICE = (
    r"(?:offices?|hubs?|studios?|labs?|laborator(?:y|ies)|plants?|headquarters|hq"
    r"|facilit(?:y|ies)|campus(?:es)?|clinics?|warehouses?|factory|shop\s+floor|building)"
)
_DAY = r"(?:mon|tues|wednes|thurs|fri)days?"
_AT = r"(?:in|at|to|from|into)\s+(?:the|our|your|one\s+of\s+our)\s+(?:[\w.,'-]+\s+){0,4}?" + _OFFICE

# Where somebody is or lives, whatever the place is called.
_HOME = re.compile(
    rf"""
    (?<![\w-])(?:(?:home|field|office)-?)?(?:based|located|situated|stationed|domiciled|settled)\s+
      (?:\w+\s+){{0,2}}?(?:in|at|near|within|out\s+of|anywhere|around|from|across|outside|inside
      |on\s+(?:the\s+(?:east|west|north|south|gulf)|{_NAME}))\b
  | (?<!data\s)\bresid(?:e|es|ing|ency)\b(?!\s+(?:with|on|programs?)\b)
  | (?<!in\s)\bresidence\b | \bresidents?\s+(?:of|only|are|need)\b
  | {_NAME}\s+residents?\b(?!\s+(?:solutions?|architect|engineer))
  | \b(?:live|living)\s+(?:and\s+work\s+)?(?:in|within|near|close|on\s+the\s+(?:east|west)
      |anywhere|there|around|inside|outside|locally)\b
  | \b(?:who|person|candidate|you|and)\s+(?:\w+\s+)?lives\s+in\b
  | \brelocat(?:e|es|ing)\b
  | \brelocation\s+(?:to|is\s+(?:required|necessary|part)|required
      |(?:package|costs?|support)\s+to)\b
  | \bcommut(?:e|able|ing)\s+(?:to|from|into|distance)\b
  | \bmov(?:e|ing)\s+to\s+(?:the\s+)?{_NAME}
  | \b(?:sit|sits|sitting)\s+(?:in|at|near|on|out\s+of)\s+(?:our\s+|the\s+)?{_NAME}
      (?!\s+(?:\w+\s+)?(?:team|organi[sz]ation|org|department|group|function|division|business
      |practice)\b)(?!\s+(?:and|&)\s+{_NAME})
  | \b(?:your|their|his|her|'s|a|the)\s+(?:home|house)\s+(?:base\s+|address\s+)?
      (?:must|needs?|has|is|should|in|within|near|close)\b
  | \bhome\s+(?:address|base|(?:office\s+)?must|needs?|has\s+to|for\s+you
      |in\s+(?:the|a)\s+(?:state|country))\b | \bis\s+where\s+(?:you|this)\b
  | \baddress\s+(?:must|in|has|is)\b | \btaxpayer\b
  | \bwork(?:s|ing|ed)?\s+(?:remotely\s+)?(?:from|out\s+of)\s+(?:home|any\b|anywhere|wherever
      |your|our|the\s+(?:[\w-]+\s+){{0,2}}?{_OFFICE}|one\s+of|inside|outside|within|abroad
      |{_NAME}|(?-i:US|UK|EU))
  | \bwork\s+(?:has\s+to|must|needs\s+to|may|is|can)\s+(?:not\s+)?(?:be\s+)?
      (?:done|performed|take\s+place|carried\s+out)\b
    """,
    _X,
)
# How the work is done: at an office, on some days, not remote, remote for a time.
_HOW = re.compile(
    rf"""
    \b{_AT}\b[^.;]{{0,80}}?\b(?:days?|week(?:ly|s)?|daily|every|each|{_DAY}|required|must|expected
      |mandatory|together|full-?time|regularly|when\s+asked)\b
  | \b(?:days?|week(?:ly)?|daily|every|each|{_DAY}|required|must|expected|mandatory|attendance
      |presence|physically|regularly|present|badge|come|gather)\b[^.;]{{0,60}}?\b{_AT}\b
  | \b\d\s*(?:-|to|or)?\s*\d?\s*(?:x|days?|times)\s*(?:/|a|per|each|in|at|on|@|from)\s*
      (?:the\s+|our\s+)?(?:week|wk|office|site|home|hq)\b
      (?![^.;]{{0,30}}\b(?:travel|training|gym)\b)
  | \b(?:one|two|three|four|five)\s+(?:or\s+\w+\s+)?days?\s+(?:a|per|each|in|at|on|from|of)\s+
      (?:the\s+|our\s+)?(?:week|office|site|home|hq|remote)\b
  | \b(?:office|anchor|on-?site)\s+days?\b | \breturn(?:ing)?\s+to\s+(?:the\s+)?office\b
  | \bdays?\s+out\s+of\s+(?:five|5)\b | \bsplit\s+(?:your\s+)?time\s+between\b
  | \b(?:bike|walk|next|close|near|from|reach|hours?\s+of|miles?\s+of)\s+(?:to\s+)?(?:our|the)\s+
      (?:{_OFFICE}|site)\b
  | \bwork(?:s|ing)?\s+(?:at|on)\s+our\b | \bwork\s+location\b | \breach\s+{_NAME}\b
  | \breports?\s+to\s+(?:the|our)\s+{_NAME}\s+{_OFFICE}\b
  | \b(?:five|four|three|two)-day\s+office\b
  | \b{_DAY}\b[^.;]{{0,40}}\b(?:office|hq|on-?site|in\s+person)\b
  | \b(?:office|hq|on-?site|in\s+person)\b[^.;]{{0,40}}\b{_DAY}\b
  | \b(?:is|are|be|an?|this|fully|%|role|position|job|work|type|setting|model|mode|style|remote|or
      |and|location|works?|working|back|meets?|together|\#li)\W+
      (?:in-?\s?office|on-?\s?site|in[- ]person|office-(?:based|first|centric))\b
      (?!\s+(?:\w+\s+)?(?:events?|retreats?|offsites?|interviews?|meet-?ups?|gatherings?|gym
      |lunch\w*|meals?|snacks?|perks?|amenities|chef|cafe|parking|fitness|trainings?|visits?
      |meetings?|collaboration|customers?|clients?|support\w*|presentations?|workshops?|demos?
      |sessions?|experiences?|teams?|leader\w*|engagements?|implementation|activation|installation
      |execution|construction|contractors?|technicians?|engineers?|staff|personnel)\b)
  | \b(?:not|no|non|never|isn't|aren't|won't|without|cannot|can't|unable)\b[^.;:]{{0,60}}?
      \bremote(?:ly)?\b
  | \bremote(?:ly)?\b[^.;:]{{0,60}}?\b(?:not|none|unavailable|until|after|once|initially
      |temporar\w*|for\s+now|for\s+the\s+first|during|probation\w*|approv\w+|case[- ]by
      |exceptions?|negotiable|considered|days?|fridays?|part(?:ial|ially|ly)|today|limited|allowed
      |elsewhere|on\s+offer)\b
  | (?<!100)(?<!100\s)%\s+remote\b
  | \b(?:partially|partly|temporarily|initially|occasional\w*|mostly|primarily|largely|semi)[- ]
      remote\b
  | ^\W*(?:on-?\s?site|in-?\s?office|in[- ]person|hybrid)(?:\s+
      (?:attendance|presence|role|position|job|required|only|\W)|\W*$)
  | \bon-?\s?site\s+(?:in|at)\s+{_NAME}
  | \bback\s+(?:in|to|on)\s+(?:the\s+)?(?:office|{_DAY}|site)\b | \bbadge\s+in\b
  | \bshifts?\s+(?:a|per)\s+week\s+at\b
  | \b(?:telework|telecommut\w+|wfh|work[- ](?:from|at)[- ]home)\b
  | \bhome\s+office\s+(?:days?|states?)\b | \brto\b
    """,
    _X,
)
# Who may apply, and where the job is offered.
_PEOPLE = (
    r"(?:candidates?|applicants?|residents?|someone|somebody|anyone|anybody|nobody|people|persons?"
    r"|individuals?|employees|hires?|contractors?)"
)
_LANDS = r"(?:states?|countr(?:y|ies)|provinces?|jurisdictions?)"
_NICKNAME = (
    r"(?-i:DMV|CONUS|SoCal|NorCal|NoVA|PNW|RTP|DFW|MSP|DACH|UKI|GCC|CEE|MENA|ANZ|AMER|Benelux"
    r"|Nordics?|Carolinas|Dakotas|Virginias|Tri-?[Ss]tate|Gulf\s+Coast|Rockies|Research\s+Triangle"
    r"|Hudson\s+Valley|Long\s+Island|New\s+England|Mason-Dixon|Lone\s+Star|SF\s+Bay|the\s+Bay"
    r"|(?:North|South|Mid)(?:east|west|ern)?|(?:Ea|We)st(?:ern)?|Central|Mountain)"
)
_WHO = re.compile(
    rf"""
    \b(?:local|domestic|stateside|in-state|out[- ]of[- ]state|national)\s+
      (?:candidates?|applicants?|only|residents?|hires?)\b
  | \blocals\b | \b(?:someone|be)\s+local\b | \blocal\s+to\b | \bout\s+of\s+state\b
  | \b{_PEOPLE}\s+(?:\w+\s+){{0,2}}?(?:in|near|around|from|on|outside|within|across|inside)\s+
      (?:the\s+)?(?:{_NAME}|(?-i:US|UK|EU)\b|states?|countr)
  | \b(?:hire|hires|hiring|employ|recruit(?:ing)?|pay)\s+(?:\w+\s+){{0,3}}?
      (?:in|within|from|across|outside)\s+(?:(?:the|these|those|the\s+following|certain|all|most
      |every|some|\d+)\s+)?(?:u\.?s\.?\s+)?(?:{_NAME}|{_LANDS}|locations?)
  | \b(?:remote|hiring|approved|eligible)\s+(?:locations?|{_LANDS})\s+(?:are|is|includes?)\b
  | \b(?:role|position|job|opening|seat|opportunity|work|placement|employment|eligibility|payroll
      |telework|availability)\s+(?:\w+\s+){{0,5}}?(?:is|are|can|may|must|will|has\s+to|needs\s+to
      |to)\s+(?:only\s+)?(?:be\s+)?(?:\w+\s+){{0,2}}?(?:open|available|limited|restricted|offered
      |possible|eligible|approved|for\s+(?:people|someone)|performed|done|filled|set\s+up|in
      |remote\s+(?:in|within|from|based))\b[^.;]{{0,60}}?
      (?:\b(?-i:[A-Z][a-z]+)|\b{_LANDS}\b|\b(?-i:US|UK|EU)\b)
  | \bremote\s+(?:role|position|job|opportunity)\s+(?:in|within|from|based\s+in)\s+(?:the\s+)?
      (?:{_NAME}|(?-i:US|UK|EU)\b)
  | \b(?:open|available|limited|restricted|eligible|offered|approved|registered|licensed)\s+
      (?:only\s+)?(?:to|in|across|for|within)\s+(?:\w+\s+){{0,4}}?
      (?:{_LANDS}|residents?|candidates?|applicants?|locations?)\b
  | \b{_LANDS}\b[^.;]{{0,70}}\b(?:we\s+(?:can|do|are\s+able|currently|cannot|can't|don't|hire
      |operate|have)|payroll|registered|employ|hire|hiring|restrict\w*|excluded|except\w*
      |not\s+(?:covered|available|eligible|possible))\b
  | \b(?:payroll|restrict\w*|exclud\w*|except\w*|registered|unable|pay\s+taxes
      |not\s+(?:able|available|eligible|open|possible|licensed|set\s+up|registered))\b
      [^.;]{{0,70}}\b{_LANDS}\b
  | \b{_LANDS}\s+(?:has\s+to|must)\s+be\b | \b{_LANDS}\s+only\b
  | \bgeographic\w*\s+(?:restrict\w*|requirement\w*|limit\w*|location)\b
  | \b(?:state|location|residency)\s+restrictions?\b
  | \b{_NICKNAME}\s+(?:\w+\s+){{0,2}}?(?:area|region|based|candidates?|applicants?|residents?|only
      |preferred|hours|time)\b
  | \b(?:in|for|from|on|below|across|throughout|within)\s+(?:either\s+)?(?:the\s+)?{_NICKNAME}\b
      (?=[^.;]{{0,60}}(?:\b(?:regions?|states|area|preferred|only|candidates?|based|remote|role
      |position|home)\b|\W*$))
  | ^\W*{_NICKNAME}\b
  | \b(?:abroad|overseas|(?:american|us|u\.s\.)\s+(?:soil|territory)|western\s+hemisphere
      |contiguous|lower\s+48|continental)\b
  | \b(?-i:Texans?|Californians?|New\s+Yorkers?|Floridians?|Canadians|Europeans|Americans)\b
      [^.;]{{0,30}}\b(?:only|welcome|need|apply|may|must|are|preferred)\b
    """,
    _X,
)
# A state in two letters or with a dot, and what stands behind "Remote -".
_SHORT_NAME = re.compile(
    rf"""
    \b(?:in|from|within|outside|near|of|across|exclud(?:ing|ed)|except|not|no|but|to|locations?
      |remote|based|states|open|live|hire):?\s+{_CODE}(?![\w&/'-])
  | (?<![\w/&.-]){_CODE}\s*-?(?:residents?|applicants?|candidates?|employees|based|only|preferred
      |metro|area|is\s+excluded)\b
  | (?-i:\bUS[- ]){_CODE}\b | \bremote\W{{1,4}}(?:in\s+)?{_CODE}\b | ^\W*{_CODE}\W*$
  | \b{_CODE}\s*[|,/]\s*{_CODE}\b
  | \b(?-i:N\.\s?[CYJMHD]|S\.\s?[CD]|W\.\s?Va)\.?(?!\w)
  | \b(?-i:Calif|Mass|Conn|Fla|Penn|Ore|Wash|Colo|Ariz|Minn|Mich|Tenn|Okla)\.
  | (?-i:\b[Rr]emote\W{{1,3}}(?:the\s+|in\s+)?(?:[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?|[A-Z]{{2}}
      (?:\s*,\s*[A-Z]{{2}})*)\W*$)
    """,
    _X,
)
_ZONE = re.compile(
    r"\b(?:overlap\w*|hours?\s+(?:ahead|behind)|in|within|must|zone\s+(?:is|has|must)|keep|working"
    r"|cover)\b[^.;]{0,50}(?-i:\b(?:UTC|GMT|[ECMP][SD]?T|CES?T|BST|IST)\b"
    r"|\b(?:Eastern|Pacific|Central|Mountain|East\s+Coast|West\s+Coast)\s+(?:[Tt]ime|[Hh]ours)\b)"
    r"|\bamericas\s+time\s?-?zones?\b",
    re.IGNORECASE,
)
_LABEL = re.compile(
    r"^\W*(?:\w+(?:/|\s+)){0,2}?(?:locations?|where(?:\s+you\s+will\s+be)?|geograph\w+|territor(?:y|ies)"
    r"|regions?|market|workplace|residence|base|locality|duty\s+station|coverage\s+area|office|hub"
    r"|site|city|state|country|hiring\s+in|time\s?-?zone|remote|in\s+office|in\s+person|schedule"
    r"|work\s*(?:place)?\s*(?:type|model|setting|arrangement|style)|telework|rto|wfh)\s*"
    r"(?:type|option|status|days?)?\s*[:|](?!\s*$)",
    re.IGNORECASE,
)
# A name of a place that our lists know, beside a word that shuts something out.
_LIMIT = re.compile(
    r"\b(?:must|only|need(?:s|ed)?|required|requirement|limit\w*|restrict\w*|unable|cannot|can't"
    r"|not\s+(?:able|open|available|eligible|hir\w+|consider\w*|accept\w*|employ\w*|offer\w*"
    r"|registered|licensed|set\s+up|possible|apply|in|cover)|do(?:es)?\s+not|don't|doesn't"
    r"|residents?|open\s+(?:to|in|across)|able\s+to\s+(?:hire|offer|employ|support|pay|run)"
    r"|allowed|permitted|approved|registered|set\s+up|outside|proximity|presence|attendance"
    r"|preferred|preference|ideally|welcome|available\s+in|local)\b",
    re.IGNORECASE,
)
_BEFORE = re.compile(
    r"(?:^|\b(?:in|from|near|around|within|outside|across|to|of|at|on|for|and|or|but|is|are|not|no"
    r"|the|this)|[:(])\W*$",
    re.IGNORECASE,
)
_OUT = re.compile(
    r"\b(?:exclud(?:es?|ed|ing)|except(?:\s+for)?|other\s+than|off\s+limits|leave\s+out|not\s+in)\b",
    re.IGNORECASE,
)
_OUT_NAME = re.compile(
    r"^\W*(?:The\s+)?[A-Z]\w+\s+(?:is|are)\s+excluded\b|\b[Ee]xcept(?:\s+for)?\s+(?:the\s+)?[A-Z][a-z]+"
)

# What speaks of something else: a task or a skill at the head of a line; the company, pay, perks
# and trips; a notice of the law. The first two are not believed when a word of a home or of a
# condition stands beside them.
_TASK = re.compile(
    r"^\W*(?:\d+\+?\s*(?:-|to)?\s*\d*\+?\s*years?|experience\w*|ability|able\s+to|familiar\w*"
    r"|proven|strong|deep|demonstrated|fluen\w+|knowledge|bs|ba|b\.s|b\.a|ms|md|jd|phd|mba"
    r"|bachelor\w*|master\w*|degree|background|proficien\w+|expert\w*|exposure|understanding"
    r"|comfort\w*|excellent|extensive|exceptional|prior|previous|track|advanced|solid|hands-on"
    r"|licensed|valid|professional|own|build|building|lead|leading|manage|managing|support"
    r"|supporting|provide|develop\w*|coordinate|run|partner|serve|champion|drive|represent"
    r"|collaborate|design|conduct|bring|identify|establish|help|maintain|oversee|attend"
    r"|communicate|translate|advise|navigate|engage|create|embed|source|monitor|direct|assist"
    r"|prepare|process|troubleshoot|participate|use|assess|take|deliver\w*|respond|follow|perform"
    r"|achieve|ensure|align|issue|mentor|enable|execute|draft|recruit|connect|expand|understand"
    r"|speak|shape|scale|operate|get|make|facilitate|administer|validate|co-lead|define|contribute"
    r"|handle|meet|act|spend|explore|hire|train|write|review|analy[sz]e|research|sell|close"
    r"|prospect|negotiate|present|plan|organi[sz]e|track|report|improve|implement|integrate|deploy"
    r"|test|teach|educate|guide|grow|generate|influence|inform|introduce|investigate|launch"
    r"|liaise|map|measure|optimi[sz]e|orchestrate|pitch|produce|promote|refine|resolve|secure"
    r"|solve|steer|strengthen|synthesi[sz]e|transform|turn|uncover|update"
    r"|work(?:ing)?\s+(?:closely|with|across|alongside|cross|directly|hand|on|knowledge)"
    r"|accountable|benefits?|perks?|lunch\w*|snacks?|catered|commuter|401)\b",
    re.IGNORECASE,
)
_OTHER = re.compile(
    r"\b(?:headquartered|founded\s+in|(?:have|with)\s+offices|offices\s+(?:located\s+)?in"
    r"|(?:trusted|backed)\s+by|(?:salary|pay|compensation)\s+range|base\s+(?:salary|pay)|on-target"
    r"|sponsor\w*|insurance|stipend|pto|vacation|holidays?|parental|401\s?\(?k\)?|espp"
    r"|stock\s+purchase|snacks|lunch(?:es)?|offsites?|retreats?|travel\w*)\b|[$£€]\s?\d",
    re.IGNORECASE,
)
# "Savings account (US only)": a perk, when no word of the job stands beside it.
_PERK = re.compile(
    r"\b(?:savings\s+accounts?|401\s?\(?k\)?|insurance|medical|dental|vision|pto|time\s+off|parental"
    r"|stipends?|espp|stock\s+purchase|holidays?|benefits?|wellness|pension|rrsp|retirement)\b",
    re.IGNORECASE,
)
_JOB = re.compile(
    r"\b(?:roles?|positions?|jobs?|candidates?|applicants?|hir(?:e|ing)|remote(?:ly)?|liv(?:e|ing)"
    r"|resid\w+|based|located|open\s+to|eligible\s+to\s+work)\b",
    re.IGNORECASE,
)
_NOTICE = re.compile(
    r"\b(?:without\s+regard|regardless\s+of|discriminat\w+|protected\s+(?:veteran|class|status)"
    r"|pursuant\s+to|privacy\s+(?:notice|policy|rights|statement|act)|fair\s+chance|criminal"
    r"|convictions?|polygraph|consumer\s+privacy|personal\s+(?:data|information)"
    r"|recruiting\s+agenc\w+|scam|fraud\w*|accommodation\w*|e-?verify)\b",
    re.IGNORECASE,
)
_LIVES_THERE = re.compile(
    r"\b(?:staff|employees|candidates|applicants|you\s+must)\s+(?:must\s+)?(?:live|reside|be\s+based)\b",
    re.IGNORECASE,
)
_CONDITION = re.compile(
    r"\b(?:must|only|(?:limited|restricted|open)\s+to|exclud\w+|except\w*|unable|reside"
    r"|residents?\s+(?:of|only)|where\s+this\s+(?:job|role|position)|hiring\s+(?:locations?|in)"
    r"|(?:based|located)\s+(?:in|job|role|position)|remote\s+(?:role\s+)?in|sits?\s+in"
    r"|(?:on-?\s?site|in[- ]person)\s+(?:in|at)|work\s+(?:from|at)\s+our)\b",
    re.IGNORECASE,
)
_TO_STAY = re.compile(
    rf"\b{_AT}\b[^.;]{{0,40}}\b(?:(?:every|each)\s+week|weekly|days?\s+(?:a|per)\s+week|required"
    rf"|daily|every\s+day)\b|\bat\s+our\s+{_NAME}\s+{_OFFICE}\b",
    re.IGNORECASE,
)


def asks_for_a_reader(sentence: str, spans: Sequence[tuple[int, int, str]]) -> bool:
    """True when the sentence speaks of a home, an office or who may apply, and not plainly of
    something else. ``spans``: the names of places in it, as `where.py` finds them."""
    home = bool(_HOME.search(sentence))
    how = bool(_HOW.search(sentence))
    if not (
        home
        or how
        or any(p.search(sentence) for p in (_WHO, _SHORT_NAME, _ZONE, _LABEL, _OUT_NAME))
        or (spans and _OUT.search(sentence))
        or (
            _LIMIT.search(sentence)
            and any(_BEFORE.search(sentence[max(0, begin - 14) : begin]) for begin, _, _ in spans)
        )
    ):
        return False
    if _NOTICE.search(sentence) and not _LIVES_THERE.search(sentence):
        return False
    if _TASK.search(sentence) and not home:
        return False
    if _PERK.search(sentence) and not _JOB.search(sentence):
        return False
    return not _OTHER.search(sentence) or bool(
        _CONDITION.search(sentence) or (how and _TO_STAY.search(sentence))
    )
