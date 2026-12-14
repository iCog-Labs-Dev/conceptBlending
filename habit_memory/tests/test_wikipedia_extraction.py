import json
from pathlib import Path
import tempfile
import unittest
from habit_memory.wikipedia_extraction import extract
from habit_memory.tests import test_pathmap_persistence as persistence
from a_quantale_theoretic_approach.core_representation.sexpr import parse_s_expr

VOCAB = "((Concept camping_knife) (Concept camping) (Concept bird) (Property flight) (FormOf birds bird))"
CONFIG = "((Perspective functional) (Perspective general) (RelationPerspective UsedFor functional))"
SAMPLE = Path(__file__).with_name("fixtures") / "wikipedia_sample.json"
ROOT = persistence.ROOT


class WikipediaExtractionTests(unittest.TestCase):
    def test_real_sample_and_aliases(self):
        result = parse_s_expr(extract(SAMPLE, VOCAB, CONFIG))[0]
        self.assertEqual(len(result[1]), 2)
        self.assertEqual(result[1][0][2], "functional")
        self.assertEqual(result[1][0][4], ["camping", "camping_knife"])
        self.assertEqual(result[1][0][5], [["camping_knife", "UsedFor", "camping"]])
        self.assertEqual(result[1][1][2], "general")
        self.assertEqual(result[1][1][4], ["bird", "flight"])
        self.assertEqual(extract(SAMPLE, VOCAB, CONFIG), extract(SAMPLE, VOCAB, CONFIG))

    def draft(self, text, vocab=VOCAB, config=CONFIG):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "sample.json"
            path.write_text(json.dumps([dict(url="https://en.wikipedia.org/wiki/Knife", sentence_id="test", text=text)]))
            return parse_s_expr(extract(path, vocab, config))[0]

    def test_negation_modal_and_unknown(self):
        for text in ("A camping knife is not used for camping.", "A camping knife may be used for camping."):
            draft = self.draft(text)[1][0]
            self.assertEqual(draft[2], "general")
            self.assertEqual(draft[5], [])
        self.assertEqual(self.draft("Unknown gizmos shimmer.")[1], [])

    def test_ambiguity_cycle_and_configurable_perspective(self):
        ambiguous = VOCAB[:-1] + " (Synonym camping tent) (Synonym camping travel))"
        result = self.draft("A camping knife is used for camping.", ambiguous)
        self.assertEqual(result[1], [])
        self.assertIn(["UnresolvedMention", "camping"], result[2])
        cycle = "((FormOf camping camp) (FormOf camp camping) (Concept camping_knife))"
        self.assertEqual(self.draft("A camping knife is used for camping.", cycle)[1], [])
        changed = CONFIG.replace("functional", "procedural")
        self.assertEqual(self.draft("A camping knife is used for camping.", config=changed)[1][0][2], "procedural")

    def test_metta_import_replay_aggregates_and_checkpoint(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            code = f'''
!(import! &self "{ROOT}/habit_memory/wikipedia_extraction.py")
!(import! &self habit_memory/wikipedia_extraction)
!(bind! &vocabulary (new-space))
!(add-atom &vocabulary (Concept camping_knife))
!(add-atom &vocabulary (Concept camping))
!(add-atom &vocabulary (Concept bird))
!(add-atom &vocabulary (Property flight))
!(add-atom &vocabulary (FormOf birds bird))
!(import-wikipedia-sample! &obs &config &vocabulary "{SAMPLE}")
!(import-wikipedia-sample! &obs &config &vocabulary "{SAMPLE}")
!(rebuild-habit-aggregates! &obs &stats)
!(test (size-atom (collapse (match &obs (HabitObservation $id) $id))) 2)
!(test (size-atom (collapse (match &obs (WikipediaSource $id $url $text) $id))) 2)
!(test (get-habit-count &stats functional camping_knife camping) 1)
!(test (get-habit-relations &stats functional camping_knife camping) ((UsedFor 1)))
!(test (get-habit-count &stats general bird flight) 1)
!(save-habit-pathmap! "{directory}/sample.paths" &obs &stats)
'''
            persistence.PathMapPersistenceTests().run_metta(directory, code)
            persistence.PathMapPersistenceTests().run_metta(directory, f'''
!(load-habit-pathmap! "{directory}/sample.paths" &obs &stats)
!(test (size-atom (collapse (match &obs (WikipediaSource $id $url $text) $id))) 2)
!(test (get-habit-count &stats functional camping_knife camping) 1)
''')


if __name__ == "__main__":
    unittest.main()
