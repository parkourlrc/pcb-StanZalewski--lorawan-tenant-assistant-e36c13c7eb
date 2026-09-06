"""Gate definitions + command/phrase matching. Three gates only (see BRAIN.md)."""
import difflib
import unicodedata

GATES: dict[str, dict] = {
    "gate_se": {
        "id": "gate_se", "name": "Brama Biuro", "display_name": "Brama Biuro (SE)",
        "dev_eui": "0000000000000001", "payload_b64": "AQ==", "fport": 1,
        "confirmed": True, "kind": "dumb",
        "patterns": ["1", "01", "biuro", "brama biuro", "brama se", "se",
                     "office", "brama 1", "brama pierwsza"],
    },
    "gate_n": {
        "id": "gate_n", "name": "Brama Główna", "display_name": "Brama Główna (N)",
        "dev_eui": "0000000000000002", "payload_b64": "AQ==", "fport": 1,
        "confirmed": True, "kind": "smart",
        "patterns": ["3", "03", "brama glowna", "glowna", "brama n",
                     "brama polnocna", "polnocna", "brama obok szlabanu",
                     "brama przy szlabanie", "brama trzecia", "north", "main gate"],
    },
    "szlaban": {
        "id": "szlaban", "name": "Szlaban", "display_name": "Szlaban",
        "dev_eui": "0000000000000003", "payload_b64": "AQ==", "fport": 1,
        "confirmed": True, "kind": "dumb",
        "patterns": ["4", "04", "szlaban", "brama 4", "barrier", "boom"],
    },
}

_NEAR_WORDS = {"obok", "przy", "kolo", "kola", "kole", "obik", "kolko"}
# distinguishing words for typo-tolerant fuzzy matching (never generic "brama")
_FUZZY = {
    "gate_se": ["biuro", "office"],
    "gate_n":  ["glowna", "polnocna", "north"],
    "szlaban": ["szlaban", "barrier"],
}


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def _tokens(s: str) -> list:
    return [t for t in "".join(c if c.isalnum() else " " for c in _fold(s)).split() if t]


def find_gate(text: str):
    toks = _tokens(text)
    tset = set(toks)

    # 1. explicit numeric codes (exact token only, never substring)
    for t in toks:
        if t in ("1", "01"):
            return GATES["gate_se"]
        if t in ("3", "03"):
            return GATES["gate_n"]
        if t in ("4", "04"):
            return GATES["szlaban"]

    has_szlaban = any(t.startswith(("szlaban", "szlabon", "slaban")) for t in toks)
    near = bool(tset & _NEAR_WORDS)

    scores = set()
    if (any(t.startswith(("glow", "polnoc")) for t in toks)
            or "north" in tset or "main" in tset or "n" in tset):
        scores.add("gate_n")
    if has_szlaban and near:            # "brama obok szlabanu" = gate NEXT TO the barrier
        scores.add("gate_n")
    if has_szlaban and not near:
        scores.add("szlaban")
    if "barrier" in tset or "boom" in tset:
        scores.add("szlaban")
    if any(t.startswith(("biur", "office")) for t in toks) or "se" in tset:
        scores.add("gate_se")

    if len(scores) == 1:
        return GATES[next(iter(scores))]
    if len(scores) > 1:
        return None   # ambiguous

    # 2. typo-tolerant fuzzy on distinguishing words only (token-level)
    fscores = set()
    for t in toks:
        if len(t) < 4:
            continue
        for gid, kws in _FUZZY.items():
            if any(difflib.SequenceMatcher(None, t, kw).ratio() >= 0.82 for kw in kws):
                fscores.add(gid)
    if len(fscores) == 1:
        return GATES[next(iter(fscores))]

    return None


def gate_allowed(gate_id: str, member_gates: str) -> bool:
    allowed = [g.strip() for g in (member_gates or "").split(",")]
    return gate_id in allowed
