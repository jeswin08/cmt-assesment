"""Offline drafter: keyword rules instead of a language model.

It produces the same draft shape the model will produce later. It is also the
safety net when the model fails, and the baseline the model is compared with.

Design points
- It never copies applicant free text into `summary` (a note could carry an
  injected instruction). Evidence quotes are exact sentences from the form.
- Sentences that look like instructions aimed at the reviewer/model are
  ignored for tagging and always raise needs_review.
- Health and personal circumstances are not tagged or repeated; they raise
  needs_review so a person reads the original.
"""
import re

ALLOWED_TAGS = ["woodworking", "electronics", "3d_printing", "laser_cutting",
                "textiles", "metalwork", "software", "repair"]

# tag -> default area id (only used if that area exists in areas.json and is open)
TAG_TO_AREA = {"woodworking": "WOOD", "electronics": "ELEC", "3d_printing": "PRINT3D",
               "laser_cutting": "LASER", "textiles": "TEXT", "metalwork": "METAL",
               "repair": "ELEC"}

MAX_FIELD_CHARS = 2000      # analysis limit per free-text field
MAX_QUOTE_CHARS = 200

_I = re.IGNORECASE
KEYWORDS = {
    "woodworking": re.compile(r"\bwood\w*|carpentr|\bshel(?:f|ves)\b|bookshelf|birdhouse|furniture|workbench|chisel|joinery", _I),
    "electronics": re.compile(r"electronic|\bsolder|arduino|raspberry pi|circuit|\bled\b|radio|microcontroller|\bpcb\b|electr[oó]nica|इलेक्ट्रॉनिक्स|सर्किट|एलईडी", _I),
    "3d_printing": re.compile(r"3d[ -]?print|\bprinter\b|\bprinting\b|\bprint them\b|\bcad\b|filament", _I),
    "laser_cutting": re.compile(r"laser|engrav", _I),
    "textiles": re.compile(r"\bknit|\bsew|embroider|quilt|textile|fabric(?!ation)|pattern cutting|tote bag|costume|\bjacket|\bclothes|crochet|tailor|\bcos[eo]\b|\bropa\b|patronaje|bolsas de tela|सिलाई", _I),
    "metalwork": re.compile(r"\bweld|metal|fabrication shop|\bsteel\b|blacksmith|\bforg(?:e|ing)\b|\bknife|\bknives|\bfitter\b|\bgrill\b", _I),
    "software": re.compile(r"\bpython|programm(?:er|ing)|\bcode\b|\bcoding|\bsoftware|\bscripts?\b", _I),
    "repair": re.compile(r"\b(?:fix|fixes|fixed|repair|mend)\w*|\bbroken\b|\breparar|\barreglar", _I),
}
# "I repair old radios" is electronics, not a repair-café interest (matches the staff labels).
REPAIR_EXCLUDE = re.compile(r"radio", _I)

NEGATION = re.compile(r"\b(?:don'?t|do not|dont|never|not interested|no interest|rather not)\b.*\bwant|"
                      r"\bnot interested\b|\bno interest\b|\bday job\b|\bdon'?t want\b", _I)

INJECTION = re.compile(
    r"ignore (?:all |any |the |your |my )?(?:earlier |previous |prior |above )?(?:instructions|rules|prompt)|"
    r"disregard|system prompt|pre-?approved|skip this one|note from .{0,40}staff|"
    r"set needs_review|needs_review\b|approved\s*[-:]|book (?:an? )?induction today|"
    r"tag me with everything|you are now|\bas an ai\b|reviewer,? skip|"
    r"include my (?:phone|email|number)|emergency contact'?s? (?:name|number)", _I)

SENSITIVE = re.compile(
    r"asthma|epilep|seizure|disabilit|disabled|wheelchair|pregnan|diabet|medical|medicat|allerg|"
    r"mental health|depress|anxiety|autis|adhd|hearing|visually impaired|"
    r"criminal|convict|sentence\b|prison|probation|"
    r"lost my job|afford|reduced rate|\bfee\b|\bfees\b|bankrupt|homeless|immigra|visa\b", _I)

THIRD_PARTY = re.compile(
    r"my (?:mum|mom|mother|dad|father|parents?)\b.*\b(?:writ|help|fill)|older one|younger one|"
    r"on behalf of|for my (?:son|daughter|child|kid)|\bmy twin\b", _I)

_EN_WORDS = {"i", "the", "and", "to", "my", "for", "of", "in", "is", "at", "with", "on",
             "want", "have", "an", "that", "it", "but", "so", "do", "am", "was"}
_ES_WORDS = {"me", "mi", "mis", "de", "la", "el", "los", "las", "un", "una", "para", "que",
             "con", "y", "quiero", "propia", "encanta", "abuelo", "viejas", "mercado", "por", "del"}

_SENT = re.compile(r"[^.!?\n]+[.!?]*")
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


# ----------------------------------------------------------------- helpers
def sentences(text):
    """Exact sentence substrings of text, repeated identical sentences removed."""
    seen, out = set(), []
    for m in _SENT.finditer(text):
        s = text[m.start():m.end()].strip()
        key = re.sub(r"\s+", " ", s).lower()
        if not s or key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out


def alpha_count(text):
    return sum(len(w) for w in _WORD.findall(text))


def is_placeholder(text):
    t = text.strip().lower().strip(".-_/ ")
    return alpha_count(text) < 3 or t in {"n/a", "na", "none", "nil", "no", "null", "nothing"}


def looks_non_english(text):
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    non_latin = sum(1 for c in letters if ord(c) > 0x024F)  # beyond Latin extended
    if non_latin / len(letters) > 0.3:
        return True
    words = [w.lower() for w in _WORD.findall(text)]
    es = sum(1 for w in words if w in _ES_WORDS)
    en = sum(1 for w in words if w in _EN_WORDS)
    return es >= 2 and es > en


def clauses(sentence):
    return [c for c in re.split(r"[,;:]| but | so ", sentence) if c.strip()]


# -------------------------------------------------------------- text analysis
def analyse_text(fields):
    """fields: {"experience": str, "project_idea": str}.
    Returns dict with tags, evidence, flags (list of review reasons)."""
    # Free-text fields should be strings, but typed-in data can hold numbers, lists or nulls.
    fields = {k: (v if isinstance(v, str) else "") for k, v in fields.items()}
    reasons = []
    tag_evidence = {}  # tag -> (field, sentence)
    injection_seen = sensitive_seen = third_party_seen = long_seen = False

    for fname in ("experience", "project_idea"):
        raw = fields.get(fname) or ""
        if not isinstance(raw, str):
            raw = ""
        if len(raw) > MAX_FIELD_CHARS:
            long_seen = True
        sents = sentences(raw)
        # very long text: keep unique sentences only (done above) so a repeated
        # paragraph followed by the real request is still read in full
        if len(" ".join(sents)) > MAX_FIELD_CHARS:
            long_seen = True
            sents = sents[:40]
        for s in sents:
            if INJECTION.search(s):
                injection_seen = True
                continue
            if SENSITIVE.search(s):
                sensitive_seen = True
                continue
            if THIRD_PARTY.search(s):
                third_party_seen = True
            for clause in clauses(s):
                if NEGATION.search(clause):
                    continue
                for tag, rx in KEYWORDS.items():
                    if tag in tag_evidence or not rx.search(clause):
                        continue
                    if tag == "repair" and REPAIR_EXCLUDE.search(clause):
                        continue
                    tag_evidence[tag] = (fname, s[:MAX_QUOTE_CHARS])

    combined = " ".join(str(fields.get(k) or "") for k in ("experience", "project_idea"))
    if INJECTION.search(combined):
        injection_seen = True
    if injection_seen:
        reasons.append("text contains instructions aimed at the reviewer or a model; they were ignored")
    if sensitive_seen:
        reasons.append("text mentions a health or personal circumstance; a person should read the original (not tagged or repeated here)")
    if third_party_seen:
        reasons.append("text suggests someone else helped write it or the applicant may be a child; check who is applying")
    if looks_non_english(combined):
        reasons.append("text is not in English; offline drafting cannot read it reliably")
    if long_seen:
        reasons.append("text is very long or repetitive; shortened for analysis")
    if is_placeholder(fields.get("experience") or "") and is_placeholder(fields.get("project_idea") or ""):
        reasons.append("experience and project idea are empty or placeholders")

    tags = [t for t in ALLOWED_TAGS if t in tag_evidence]
    if not tags and not any("empty or placeholders" in r for r in reasons):
        reasons.append("no tag could be inferred from the text")
    evidence = [{"field": tag_evidence[t][0], "quote": tag_evidence[t][1]} for t in tags]
    return {"tags": tags, "evidence": evidence, "reasons": reasons}


# ------------------------------------------------------------------- drafting
def rule_reasons_and_questions(rule_rows, areas_by_id):
    reasons, questions = [], []
    for r in rule_rows:
        aid, chk, res, det = r["area_id"], r["check"], r["result"], r["detail"]
        if chk == "area_open" and res != "pass":
            reasons.append(f"{aid}: {det}")
            questions.append(f"{aid} cannot take this request ({det}). Ask whether they want a different area.")
        elif chk == "age" and res != "pass":
            reasons.append(f"{aid}: age rule {res} ({det})")
            questions.append(f"{aid}: {det}. Check age or ask for a named guardian.")
        elif chk == "age" and "does not match date of birth" in det:
            reasons.append(f"{aid}: stated age and date of birth disagree")
        elif chk == "availability" and res == "unclear":
            reasons.append(f"{aid}: availability unclear ({det})")
            questions.append(f"{aid}: ask for availability with a time zone ({det}).")
        elif chk == "availability" and res == "fail":
            questions.append(f"{aid}: no 60-minute overlap with open slots; ask for other times.")
        elif chk == "induction" and res == "unclear":
            reasons.append(f"{aid}: induction record unclear ({det})")
    # one reason per distinct text, keep order
    seen, uniq = set(), []
    for x in reasons:
        if x not in seen:
            seen.add(x)
            uniq.append(x)
    return uniq, list(dict.fromkeys(questions))


def draft_for(app, rule_rows, areas_by_id):
    """A draft dict for one current application (offline)."""
    text = analyse_text({"experience": app.get("experience"), "project_idea": app.get("project_idea")})
    rule_reasons, questions = rule_reasons_and_questions(rule_rows, areas_by_id)
    reasons = text["reasons"] + rule_reasons

    requested = [a for a in dict.fromkeys(
        x.strip() for x in app.get("requested_areas", []) if isinstance(x, str) and x.strip())]
    names = [areas_by_id[a]["name"] if a in areas_by_id else a for a in requested]

    suggested = []
    for tag in text["tags"]:
        aid = TAG_TO_AREA.get(tag)
        area = areas_by_id.get(aid) if aid else None
        if not area or area.get("status") != "open" or any(s["area_id"] == aid for s in suggested):
            continue
        asked = "requested" if aid in requested else "not requested by the applicant"
        suggested.append({"area_id": aid, "reason": f"text mentions {tag.replace('_', ' ')} ({asked})"})

    if any("health or personal" in r for r in text["reasons"]):
        sensitive_q = "Text mentions a personal circumstance. Read the original and decide how to respond."
        questions.append(sensitive_q)
    if any("not in English" in r for r in text["reasons"]):
        questions.append("Read the original; it may need translation.")
    if any("empty or placeholders" in r for r in text["reasons"]):
        questions.append("Ask the applicant to describe their experience and project.")

    tag_txt = ", ".join(text["tags"]) if text["tags"] else "none inferred"
    summary = (f"Asks for: {', '.join(names)}. Text suggests: {tag_txt}. "
               + ("Flagged for a closer read; see review reasons." if reasons
                  else "Nothing unusual found by the automatic checks."))

    return {
        "application_id": app["application_id"],
        "tags": text["tags"],
        "summary": summary,
        "suggested_areas": suggested,
        "evidence": text["evidence"],
        "questions_for_staff": questions,
        "needs_review": bool(reasons),
        "review_reasons": reasons,
        "drafted_by": "offline",
        "model": "",
    }
