import unittest

from voice_prompter.align import advance, normalize, tokenize

SCRIPT = ("Cześć, nazywam się Kamil i dzisiaj pokażę wam, jak działa nasz nowy warsztat "
          "samochodowy w Reykjavíku. Wymiana opon zajmuje około czterdziestu minut, a klient "
          "dostaje powiadomienie SMS, kiedy auto jest gotowe.")
NORMS = [t.norm for t in tokenize(SCRIPT)]


def idx(word: str) -> int:
    return NORMS.index(normalize(word))


class NormalizeTest(unittest.TestCase):
    def test_strips_case_punctuation_and_diacritics(self):
        self.assertEqual(normalize("Cześć,"), "czesc")
        self.assertEqual(normalize("Reykjavíku."), "reykjaviku")
        self.assertEqual(normalize("łódź"), "lodz")
        self.assertEqual(normalize("—"), "")


class TokenizeTest(unittest.TestCase):
    def test_keeps_original_text_and_marks_line_breaks(self):
        toks = tokenize("Ala ma\nkota.")
        self.assertEqual([t.text for t in toks], ["Ala", "ma", "kota."])
        self.assertEqual([t.newline for t in toks], [False, False, True])

    def test_marks_paragraphs_after_blank_lines(self):
        toks = tokenize("\nJeden dwa.\n\n\nTrzy\ncztery")
        self.assertEqual([t.text for t in toks], ["Jeden", "dwa.", "Trzy", "cztery"])
        self.assertEqual([t.newline for t in toks], [False, False, True, True])
        self.assertEqual([t.paragraph for t in toks], [False, False, True, False])

    def test_drops_bracketed_notes(self):
        toks = tokenize("w półtora tygodnia. [SPRAWDŹ: ile firm; „z partnerem”] To był\n[formularz do ustawienia]\nKoniec")
        self.assertEqual([t.text for t in toks], ["w", "półtora", "tygodnia.", "To", "był", "Koniec"])
        self.assertFalse(toks[-1].paragraph)

    def test_drops_notes_spanning_several_lines(self):
        toks = tokenize("Koniec filmu.\n\n[SPRAWDŹ 1: coś\n\nSPRAWDŹ 2: coś innego]\n[GDYBY KTOŚ DOPYTAŁ]\nPo notatce [jeszcze\njedna] dalej")
        self.assertEqual([t.text for t in toks], ["Koniec", "filmu.", "Po", "notatce", "dalej"])


class AdvanceTest(unittest.TestCase):
    def test_moves_word_by_word_when_reading(self):
        pos = 0
        for n in range(1, 8):
            pos = advance(NORMS, pos, NORMS[:n])
            self.assertEqual(pos, n)

    def test_tolerates_misheard_and_skipped_words(self):
        heard = ["wymiana", "opon", "zajmuje", "okolo", "czterdziestu"]  # 'około' -> ok, skips nothing
        self.assertEqual(advance(NORMS, idx("Wymiana"), heard), idx("czterdziestu") + 1)
        heard = ["wymiana", "opony", "zajmuje", "czterdziestu"]  # misheard + skipped word
        self.assertEqual(advance(NORMS, idx("Wymiana"), heard), idx("czterdziestu") + 1)

    def test_stays_put_while_improvising(self):
        pos = idx("Wymiana")
        heard = ["no", "to", "teraz", "powiem", "coś", "od", "siebie"]
        self.assertEqual(advance(NORMS, pos, [normalize(w) for w in heard]), pos)

    def test_single_short_word_does_not_jump_far(self):
        pos = 0
        self.assertEqual(advance(NORMS, pos, ["a"]), pos)  # 'a' appears much later in the script

    def test_far_jump_needs_more_evidence_the_further_it_goes(self):
        pos = 0
        self.assertEqual(advance(NORMS, pos, ["klient"]), pos)
        # 25 words ahead: two on-topic words said off-script are not enough any more
        self.assertEqual(advance(NORMS, pos, ["klient", "dostaje"]), pos)
        # near-verbatim reading of that spot (prompter fell far behind) still catches up
        heard = ["klient", "dostaje", "powiadomienie", "sms", "kiedy", "auto"]
        self.assertEqual(advance(NORMS, pos, heard), idx("auto") + 1)

    def test_ad_lib_with_script_words_moves_only_a_little(self):
        # speaker adds own words that also occur further down the script
        pos = idx("Wymiana")
        heard = [normalize(w) for w in ["no", "i", "klient", "dostaje", "wtedy", "powiadomienie"]]
        self.assertEqual(advance(NORMS, pos, heard), pos)

    def test_prefers_the_nearer_match(self):
        norms = [normalize(w) for w in ["raz", "dwa", "trzy", "cztery", "testy", "kod", "pięć", "sześć", "siedem", "osiem", "dziewięć", "dziesięć", "jedenaście", "testy", "kod"]]
        self.assertEqual(advance(norms, 2, ["testy", "kod"]), norms.index("kod") + 1)

    def test_lagging_recognition_still_moves_several_words(self):
        pos = idx("Wymiana")
        heard = ["opon", "zajmuje", "okolo", "czterdziestu", "minut", "klient"]
        self.assertEqual(advance(NORMS, pos, heard), idx("klient") + 1)

    def test_jumps_back_only_on_strong_reread(self):
        pos = idx("kiedy")
        self.assertEqual(advance(NORMS, pos, ["warsztat"]), pos)
        heard = ["nasz", "nowy", "warsztat", "samochodowy"]
        self.assertEqual(advance(NORMS, pos, heard), idx("samochodowy") + 1)

    def test_never_runs_past_the_end(self):
        pos = advance(NORMS, len(NORMS) - 2, NORMS[-3:])
        self.assertEqual(pos, len(NORMS))
        self.assertEqual(advance(NORMS, pos, ["gotowe"]), len(NORMS))

    def test_empty_inputs(self):
        self.assertEqual(advance([], 0, ["x"]), 0)
        self.assertEqual(advance(NORMS, 3, []), 3)


if __name__ == "__main__":
    unittest.main()
