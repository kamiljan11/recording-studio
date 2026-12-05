"""Script tokenizing and speech-to-script alignment (pure functions, no I/O)."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

# The speaker reads in order and only adds words of their own, so the position should creep forward,
# not leap. Words said off-script often also appear further down the script (same topic), so the
# further ahead a match is, the more in-order words it must share with what was just heard.
LOOKAHEAD = 15          # normal forward search window (words)
CATCHUP = 40            # wider window, only for near-verbatim reading after the prompter fell behind
LOOKBEHIND = 60         # how far back a re-read can jump
HEARD_WINDOW = 6        # recent heard words used for matching
NEAR = 3                # distance below which a move is not penalized when ranking matches
MID = 8                 # skipping 1-7 words needs two solid words in order (one stray word must not creep)
MID_MIN_SCORE = 2.0
FAR_MIN_SCORE = 3.5     # up to LOOKAHEAD: four words in order (three alone can be an ad-lib)
CATCHUP_MIN_SCORE = 4.0 # up to CATCHUP: four solid words in order (near-verbatim)
DIST_PENALTY = 0.15     # per word beyond NEAR, so a nearer match wins unless a far one is clearly better
BACK_MIN_SCORE = 3.5    # jumps backwards need even more

_WORD = re.compile(r"\S+")
_NOTE = re.compile(r"\[[^\]\n]*\]")  # [notes for the author] are not read aloud


@dataclass(frozen=True)
class Token:
    text: str        # as written in the script (with punctuation)
    norm: str        # normalized for matching ("" for pure punctuation)
    newline: bool    # a line break precedes this token
    paragraph: bool = False  # a blank line precedes this token


def normalize(word: str) -> str:
    """Lowercase, strip diacritics and punctuation: 'Cześć,' -> 'czesc'."""
    word = word.lower().replace("ł", "l")
    decomposed = unicodedata.normalize("NFKD", word)
    return "".join(c for c in decomposed if c.isalnum())


def tokenize(script: str) -> list[Token]:
    """Split the script into display tokens; drops [bracketed notes], keeps line/paragraph breaks."""
    tokens: list[Token] = []
    blank_before = False
    in_note = False  # inside a [note] that spans several lines
    for raw in script.splitlines():
        line = raw
        if in_note:
            close = line.find("]")
            if close < 0:
                continue  # whole line belongs to the note: not read, not a paragraph break
            line, in_note = line[close + 1:], False
        line = _NOTE.sub(" ", line)
        if (start := line.find("[")) >= 0:  # an unclosed "[" opens a note that ends on a later line
            line, in_note = line[:start], True
        words = _WORD.findall(line)
        if not words:
            if not raw.strip():  # a line holding only a [note] is not a paragraph break
                blank_before = bool(tokens)
            continue
        for i, w in enumerate(words):
            first = i == 0 and bool(tokens)
            tokens.append(Token(w, normalize(w), newline=first, paragraph=first and blank_before))
        blank_before = False
    return tokens


# Common Polish function words (normalized: no diacritics, "ł" -> "l"). They occur in every sentence, also in
# whatever the speaker adds off-script, so like short words they prove little about the position.
_COMMON = frozenset(["nie", "sie", "jest", "tak", "jak", "ale", "czy", "bo", "juz", "tez", "tylko", "jeszcze", "wiec", "ze", "zeby", "jesli", "kiedy", "gdy", "albo", "lub", "oraz", "aby", "ten", "ta", "te", "tego", "tym", "tej", "ktory", "ktora", "ktore", "ktorych", "co", "cos", "ktos", "sobie", "siebie", "jego", "jej", "ich", "mnie", "mam", "ma", "masz", "moze", "bardzo", "potem", "teraz", "tutaj", "wtedy", "nawet", "czyli", "przez", "dla", "jeden", "jedna", "jedno", "tam", "bedzie", "byl", "byla", "bylo", "sa", "sam", "sama", "samo", "cale", "caly", "wszystko", "naprawde", "wlasnie", "prostu", "no"])


def _weight(word: str) -> float:
    # Short words ("i", "w", "do") and common function words occur everywhere, so they prove little.
    return 0.5 if len(word) <= 2 or word in _COMMON else 1.0


def words_match(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    if min(len(a), len(b)) < 4:
        return False
    return SequenceMatcher(None, a, b).ratio() >= 0.75


def _score_ending_at(norms: list[str], end: int, heard: list[str]) -> float:
    """Weighted ordered match of `heard` against the script ending at index `end`.

    The last heard word must match norms[end]; earlier heard words are matched
    backwards allowing skipped/misheard words on either side.
    """
    if not words_match(heard[-1], norms[end]):
        return 0.0
    score = _weight(norms[end])
    s = end - 1
    for h in reversed(heard[:-1]):
        # look back up to 2 script words for this heard word
        for k in range(s, max(s - 3, -1), -1):
            if words_match(h, norms[k]):
                score += _weight(norms[k])
                s = k - 1
                break
        if s < 0:
            break
    return score


def _tail(norms: list[str], end: int, heard: list[str]) -> int:
    """How many of the most recent heard words, without a gap among them, match the script ending at `end`.

    Reading aloud gives an unbroken run of matches; off-script words mixed with a few that also occur in the
    script give scattered matches, so the run stays short.
    """
    if not words_match(heard[-1], norms[end]):
        return 0
    run, s = 1, end - 1
    for h in reversed(heard[:-1]):
        for k in range(s, max(s - 3, -1), -1):
            if words_match(h, norms[k]):
                run, s = run + 1, k - 1
                break
        else:
            return run
        if s < 0:
            break
    return run


def _need(dist: int) -> tuple[float, int]:
    """(score, unbroken run of heard words) needed to move `dist` words ahead (dist = matched index - pos)."""
    if dist <= 0:
        return 1.0, 1   # the very next word: one solid word is enough
    if dist < MID:
        return MID_MIN_SCORE, 2
    if dist < LOOKAHEAD:
        return FAR_MIN_SCORE, 3
    return CATCHUP_MIN_SCORE, 4


def advance(norms: list[str], pos: int, heard: list[str]) -> int:
    """Return the new position (index of the next word to read).

    `pos` is the current position, `heard` the most recent recognized words
    (normalized, oldest first). Moves forward on evidence, stays put when the
    speaker improvises, jumps back only on strong evidence of re-reading.
    """
    heard = [w for w in heard if w][-HEARD_WINDOW:]
    if not heard or not norms:
        return pos
    best_end, best_rank = None, float("-inf")
    for end in range(max(pos - 1, 0), min(pos + CATCHUP, len(norms))):
        score = _score_ending_at(norms, end, heard)
        need_score, need_run = _need(end - pos)
        if score < need_score or _tail(norms, end, heard) < need_run:
            continue
        rank = score - DIST_PENALTY * max(0, end - pos - NEAR)
        if rank > best_rank:
            best_end, best_rank = end, rank
    if best_end is not None:
        return max(pos, best_end + 1)
    for end in range(pos - 2, max(pos - LOOKBEHIND, 0) - 1, -1):
        if end >= 0 and _score_ending_at(norms, end, heard) >= BACK_MIN_SCORE:
            return end + 1
    return pos
