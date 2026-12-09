"""Relevant suggested questions (A10b): rank the intents (and a few rule-book questions) against what the user typed.

Each suggestion is a question that really answers for the asker: an intent question (intents.py) or a rule-book question
the rule book's fast path answers without the LLM. Scoring is general: shared words and synonyms with an intent's trigger
phrases, its doc line and its example questions, weighted by how rare the word is; a topic lexicon (below) folds
everyday words to a topic. A named person or role adds a little to the intents about people.
"""
import difflib
import math
import re
from dataclasses import dataclass

from ai import intents
from ai.rag import _stem
from engine import kpi

# ---------------------------------------------------------------- topics of the intents
TOPIC = {
    "missed_target": "score", "below_target": "score", "worst": "score", "best": "score", "ranking": "score",
    "team_status": "score", "score_trend": "score", "my_score": "score",
    "behind": "visits", "completion": "visits", "not_checked_in": "visits", "target_gap_today": "visits",
    "visits_today": "visits", "market_day": "visits",
    "absent": "absence", "leave": "absence", "late": "absence", "present_today": "absence",
    "escalations_to_me": "escalations", "open_escalations": "escalations",
    "pending_plans": "plans", "open_tasks": "tasks", "what_today": "tasks", "invalid_visits": "quality",
    "sales": "sales", "team_size": "people", "person": "people", "leave_ranking": "absence", "area": "area", "compare": "score",
    "headline": "score", "attention": "score", "overdue_tasks": "tasks", "tasks_by_me": "tasks", "escalations_resolved": "escalations",
    "oldest_escalation": "escalations", "invalid_by_reason": "quality", "invalid_ranking": "quality", "outlet_counts": "area",
    "my_manager": "people", "plan_tomorrow": "plans", "outlets_left": "visits", "at_target_count": "score"}
# Questions to offer for each intent (each one must be matched by that intent: tests check it). `person` is built per asker.
EXAMPLES = {
    "missed_target": ["Who missed their target this week?", "Who missed the target yesterday?"],
    "below_target": ["Who is below target?", "Who has not reached the target?"],
    "behind": ["Who is behind today?", "Who is falling behind the usual pace?"],
    "worst": ["Which DSR is worst?", "Who needs coaching?"], "best": ["Who is the best?"],
    "ranking": ["Show me the ranking"], "team_status": ["How is my team doing?", "Give me an overview"],
    "score_trend": ["Is my score improving?"], "my_score": ["What is my score?"],
    "completion": ["What is the visit completion?"],
    "absent": ["Who was absent?", "Who didn't turn up?"], "leave": ["Who is on leave?"], "late": ["Who started late?"],
    "not_checked_in": ["Who has not checked in yet?"], "escalations_to_me": ["Escalations waiting for me"],
    "open_escalations": ["Who has open escalations?", "Any open escalations?", "How many escalations are open?"],
    "target_gap_today": ["How many more visits do we need today?", "How far are we from today's target?"],
    "visits_today": ["How many visits today?", "How many outlets were visited today?"],
    "present_today": ["How many are working today?"],
    "pending_plans": ["Which plans are waiting for approval?", "Are there any pending plans?",
                      "How many plans are waiting for approval?"],
    "open_tasks": ["What are my open tasks?", "How many tasks are pending?"],
    "what_today": ["What should I do today?", "What needs my attention?"],
    "invalid_visits": ["Any invalid visits this month?", "Who has fake GPS visits?", "Who has the most bad visits?"],
    "sales": ["Show me the sales", "Who sold the most?", "How are the sales this month?"],
    "market_day": ["How many market days did the TSEs have?"], "team_size": ["How many DSRs do I have?", "Who is in my team?"],
    "leave_ranking": ["Who took the most leaves?", "Who was absent the most?", "Who took the fewest leaves?"],
    "area": ["Who covers an area?", "List all beats in my team", "Which beats are on Monday?"], "compare": ["Compare two DSRs"],
    "headline": ["How are things?", "Any issues I should know about?"], "attention": ["Who needs attention?"],
    "overdue_tasks": ["Which tasks are overdue?"], "tasks_by_me": ["Which tasks did I assign?"],
    "escalations_resolved": ["How many escalations were resolved?"], "oldest_escalation": ["Which escalation has waited longest?"],
    "invalid_by_reason": ["How many visits were invalid because of mock GPS?"], "invalid_ranking": ["Who has the most invalid visits?"],
    "outlet_counts": ["How many outlets do we cover?"], 
    "plan_tomorrow": ["What is my plan for tomorrow?"], "outlets_left": ["How many outlets are left today?"],
    "at_target_count": ["How many people are at the score target?"]}
# Rule-book questions: each is answered by the rule book's fast path (confident, with its file, no LLM call).
RULE_QUESTIONS = ["What is the geo-fence rule?", "How long must a visit last?", "What is a genuine visit?",
                  "What is the DSR daily target?", "Who approves a plan?", "What is an invalid visit?",
                  "What does mock GPS mean?"]
ROLE_FALLBACK_TOPICS = ("score", "visits", "tasks")
PEOPLE_INTENTS = {"person", "team_size", "ranking", "worst", "best", "compare"}
WEAK = {"person", "persons", "people"}            # generic nouns: they hint at a topic but never outweigh a real topic word

# ---------------------------------------------------------------- general vocabulary: everyday words -> topic
LEXICON = {
    "sales": "sales sale sell sells selling sold seller sellers revenue turnover income money billing billed bill bills "
             "invoice invoiced invoices achievement order orders ordered earning earnings earn earned rupees",
    "absence": "absent absentee absentees absence bunk bunking bunked truant leave leaves holiday "
               "holidays off away missing attendance present late lateness noshow vacation sick",
    "escalations": "escalation escalations escalate escalated complaint complaints issue issues unresolved senior seniors "
                   "superior superiors problem problems concern concerns grievance grievances raised",
    "visits": "visit visits outlet outlets shop shops store stores call calls coverage checkin checkins progress left "
              "remaining market",
    "area": "area areas locality localities beat beats territory territories patch neighbourhood neighborhood layout nagar "
            "colony junction ward",
    "score": "score scores performance performer performers perform performing target targets weak weakest worst lowest "
             "bottom dragging drag rank ranking best top achiever below missed miss underperform underperforming track "
             "improving improve",
    "plans": "plan plans approval approvals approve approved approving stuck signoff authorise authorize authorisation "
             "sanction clearance",
    "quality": "invalid dodgy fake faked cheating cheat cheated gps mock spoof spoofed suspicious bogus fraud fraudulent "
               "quality flagged",
    "people": "people person persons member members report reports reporting reportee reportees subordinate subordinates "
              "hierarchy headcount staff",
    "tasks": "task tasks todo todos action actions chore chores errand errands priority priorities urgent attention focus",
    "rules": "rule rules policy policies minimum maximum allowed permitted count counts counted genuine real valid proper definition define "
             "meaning mean means geo fence geofence radius metres meters limit cap threshold requirement criteria "
             "duration length time long minutes minute hours must required mandatory distance proximity"}
PHRASES = [(r"\b(show|showing|shows|turn|turning|turned|turns) up\b", " absent "),
           (r"\bskipp?(ed|ing|s)? (work|office|duty|days?)\b", " absent "), (r"\bno[- ]shows?\b", " absent "),
           (r"\bsign[- ]?offs?\b", " signoff "), (r"\bto[- ]?dos?\b", " todo "), (r"\bpending (work|jobs?)\b", " todo "),
           (r"\b(work|jobs?)\b.{0,12}\b(pending|left|outstanding|to do)\b", " todo "), (r"\bwhat (should|can|do) i do\b", " todo "), (r"\bcheck[- ]?ins?\b", " checkin "),
           (r"\bon track\b", " track "),
           (r"\b(works?|working|sits?) under\b|\b(under|below) me\b", " reportee "), (r"\bhow long\b", " duration length "),
           (r"\bwhat (is|are) an?\b|\bwhat counts?\b|\bexplain\b|\bmeaning of\b", " define "), (r"\bgeo[- ]?fence\b", " geofence "),
           (r"\bwho (is )?(covering|covers|handles?|looks after)\b|\bworking (in|at|on|around)\b", " area "),
           (r"\bin (my|the|our) team\b", " reportee "), (r"\bhow (close|near|far)\b", " distance proximity radius "),
           (r"\bhow (many|much) (minutes?|hours?|seconds?|metres?|meters?)\b", " duration length ")]
STOP = set("""a an the of to in on at for is are was were be been do does did i me my we our you your it its this that these
those and or but with by from as about what who which how why when where whom can could should would will not no any all
some there their they them he she his her up down out over so much many give tell please list are am have has had get got
into than then too very just also only own same other more most such""".split())
ROLE_WORDS = {"dsr", "dsrs", "tse", "tses", "asm", "asms", "rsm", "rsms", "rep", "reps", "cluster", "clusters", "salesman",
              "salesmen", "executive", "executives", "manager", "managers"}
_FOLD, _FOLD_WORDS = {}, []
for _topic, _words in LEXICON.items():
    for _w in _words.split():
        _FOLD.setdefault(_w, _topic)
        _FOLD.setdefault(_stem(_w), _topic)
        _FOLD_WORDS.append(_w)


def _fold(word: str):
    """The topic of a word; a word that is almost a lexicon word ('leavs', 'absnt') folds to that word's topic."""
    topic = _FOLD.get(word) or _FOLD.get(_stem(word))
    if topic or len(word) < 5:
        return topic
    close = difflib.get_close_matches(word, _FOLD_WORDS, 1, 0.84)
    return _FOLD[close[0]] if close else None


def weighted(question: str) -> dict:
    """What the question is made of: {'@topic' or word: weight}. Weak generic words (person, people) count a third."""
    text = question.lower().replace("'", "")
    for pattern, repl in PHRASES:
        text = re.sub(pattern, repl, text)
    out = {}
    for word in re.findall(r"[a-z]+", text):
        if word in STOP:
            continue
        topic = _fold(word)
        token = "@" + topic if topic else _stem(word)
        out[token] = out.get(token, 0) + (0.3 if word in WEAK else 1)
    return out


def _tokens(text: str) -> list:
    """Words of a text: phrases normalised, topic words folded to '@topic', other words stemmed, stop words dropped."""
    text = text.lower().replace("'", "")
    for pattern, repl in PHRASES:
        text = re.sub(pattern, repl, text)
    out = []
    for word in re.findall(r"[a-z]+", text):
        if word in STOP:
            continue
        topic = _FOLD.get(word) or _FOLD.get(_stem(word))
        out.append("@" + topic if topic else _stem(word))
    return out


# ---------------------------------------------------------------- candidates
@dataclass
class Candidate:
    name: str            # intent name, or 'rule:<n>'
    topic: str
    examples: list
    bag: set


def _pattern_words(pattern: str) -> str:
    return " ".join(re.findall(r"[a-z]{3,}", re.sub(r"\\.", " ", pattern)))


def _build() -> list:
    cands = []
    for intent in intents.INTENTS:
        if intent.name == "my_manager":                 # names a person outside V_SCOPE: answered, never suggested
            continue
        examples = EXAMPLES.get(intent.name, [])
        text = " ".join([intent.doc, intent.name.replace("_", " ")] + examples + [_pattern_words(p) for p in intent.patterns])
        bag = {t for t in _tokens(text) if not t.startswith("@")} | {"@" + TOPIC[intent.name]}   # only its own topic word
        if intent.name == "person":
            bag |= {t for t in _tokens("how is a person doing") if not t.startswith("@")}
        cands.append(Candidate(intent.name, TOPIC[intent.name], examples, bag))
    for n, question in enumerate(RULE_QUESTIONS):
        cands.append(Candidate(f"rule:{n}", "rules", [question], {t for t in _tokens(question) if not t.startswith("@")} | {"@rules"}))
    return cands


_CACHE = {}


def candidates() -> list:
    if "c" not in _CACHE:
        cands = _build()
        df = {}
        for c in cands:
            for t in c.bag:
                df[t] = df.get(t, 0) + 1
        _CACHE.update(c=cands, idf={t: math.log(1 + len(cands) / n) for t, n in df.items()})
    return _CACHE["c"]


def _allowed(cand: Candidate, role: str) -> bool:
    """A DSR has nobody under them: team intents are not offered. Everybody gets the rule-book questions."""
    if cand.name.startswith("rule:") or cand.name == "person":
        return True
    intent = next(i for i in intents.INTENTS if i.name == cand.name)
    return not (role == "DSR" and intent.needs_team)


def _person_example(viewer: str, role: str) -> str:
    """'How is DS008 doing?' for the lowest scoring person the asker may see (a DSR: themselves)."""
    people = [p for p in kpi.kpi_people(viewer) if p["score_pct"] is not None] if role != "DSR" else []
    return f"How is {people[0]['persona_code'] if people else viewer} doing?"


def _area_examples(viewer: str, role: str) -> list:
    """Area questions that answer for this asker: the first area in their scope, the beats of the team, a weekday."""
    rows = kpi.area_rows(viewer)
    out = [f"Who covers {rows[0]['area']}?"] if rows else []
    more = ["Which beats do I cover?", "Which beats are on Monday?", "Which beat am I on today?"] if role == "DSR" else \
        ["List all beats in my team", "Which beats are on Monday?", "Which beats are on Friday?"]
    return out + more


def _compare_example(viewer: str):
    """'Compare DS008 and DS006' for the two lowest scoring people the asker may see, None when there are fewer than two."""
    people = [p["persona_code"] for p in kpi.kpi_people(viewer)]
    return f"Compare {people[0]} and {people[1]}" if len(people) > 1 else None


def examples(cand: Candidate, viewer: str, role: str) -> list:
    """The questions a candidate offers this asker (built per asker for person, area and compare)."""
    if cand.name == "person":
        return [_person_example(viewer, role)]
    if cand.name == "area":
        return _area_examples(viewer, role)
    if cand.name == "compare":
        one = _compare_example(viewer)
        return [one] if one else []
    return cand.examples


def _score(cand: Candidate, counts: dict, idf: dict, role_named: bool) -> float:
    """Topic words count every time they occur and weigh 8 times a plain word; rare words weigh more."""
    total = 0.0
    for t, n in counts.items():
        if t in cand.bag:
            total += idf[t] * (4.0 * n if t.startswith("@") else 0.5)
    if role_named and cand.name in PEOPLE_INTENTS:
        total += 1.0
    return total


def suggest_detailed(question: str, role: str, viewer: str, limit: int = 4) -> list:
    """The `limit` best questions for what was typed: [{text, name, topic, score}], restricted to the asker's role.

    The topics are ranked by their best intent; the best topic gives its questions first (one per intent in score order,
    then the second question of each, ...), the next topic fills what is left. Nothing scores: the role's fixed list.
    """
    cands = [c for c in candidates() if _allowed(c, role)]
    idf = _CACHE["idf"]
    counts = weighted(question)
    named = bool(set(counts) & {_stem(w) for w in ROLE_WORDS}) or bool(re.search(r"\b[a-z]{2}\d{3}\b", question.lower()))
    scored = [(_score(c, counts, idf, named), i, c) for i, c in enumerate(cands)]
    scored = sorted((r for r in scored if r[0] > 0), key=lambda r: (-r[0], r[1]))
    if not scored:
        return _role_list(role, viewer, limit)
    topics = {}
    for r in scored:
        topics.setdefault(r[2].topic, []).append(r)
    order = sorted(topics, key=lambda t: (-topics[t][0][0], scored.index(topics[t][0])))
    out, seen = [], set()

    for topic in order:
        for depth in range(4):
            for score, _, c in topics[topic]:
                ex = examples(c, viewer, role)
                if depth < len(ex) and ex[depth] not in seen and len(out) < limit:
                    seen.add(ex[depth])
                    out.append({"text": ex[depth], "name": c.name, "topic": c.topic, "score": score})
        if len(out) >= limit:
            break
    for score, _, c in [(0.0, 0, c) for c in cands if c.topic == order[0]] + [(0.0, 0, c) for c in cands]:
        for text in examples(c, viewer, role):         # still short: the rest of the best topic, then anything allowed
            if text not in seen and len(out) < limit:
                seen.add(text)
                out.append({"text": text, "name": c.name, "topic": c.topic, "score": score})
    return out[:limit]


def _role_list(role: str, viewer: str, limit: int) -> list:
    """The fixed questions of the role (nothing in the question scored)."""
    out = []
    for q in intents.suggestions(role, limit):
        intent = intents.match(q)
        out.append({"text": q, "name": intent.name if intent else "?", "topic": TOPIC.get(intent.name if intent else "", "score"), "score": 0.0})
    return out


def suggest(question: str, role: str, viewer: str, limit: int = 4) -> list:
    """Up to `limit` relevant questions as text (what ai_ask returns as `suggestions`)."""
    return [s["text"] for s in suggest_detailed(question, role, viewer, limit)]
