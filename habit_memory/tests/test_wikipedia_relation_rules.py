import unittest
from habit_memory.tests import test_wikipedia_extraction as extraction_tests


class WikipediaRelationRuleTests(unittest.TestCase):
    def drafts(self, text):
        return extraction_tests.WikipediaExtractionTests().draft(text,
            "((Concept hammer) (FormOf hammers hammer) (Concept head) (Concept handle) "
            "(Concept knife) (Concept throwing) (Concept scissors) (Concept cutting) "
            "(Concept screwdriver) (Concept tool) (Concept turning_screws))",
            "((Perspective functional) (Perspective structural) (Perspective taxonomic) "
            "(Perspective general) (RelationPerspective UsedFor functional) "
            "(RelationPerspective HasA structural) (RelationPerspective IsA taxonomic))")[1]

    def relations(self, text):
        return {tuple(r) for d in self.drafts(text) for r in d[5]}

    def test_five_development_misses(self):
        self.assertEqual(self.relations("Most hammers consist of a weighted head and a handle."),
                         {("hammer", "HasA", "head"), ("hammer", "HasA", "handle")})
        self.assertIn(("screwdriver", "UsedFor", "turning_screws"), self.relations(
            "A screwdriver is a tool, manual or powered, used for turning screws."))
        self.assertEqual(self.relations("Scissors are usually used for cutting."), {("scissors", "UsedFor", "cutting")})
        self.assertEqual(self.relations("A knife designed and weighted for throwing."), {("knife", "UsedFor", "throwing")})

    def test_negation_alternatives_and_clause_boundaries(self):
        for text in ("Hammers do not consist of a head and a handle.",
                     "A knife might be designed and weighted for throwing.",
                     "Scissors are not usually used for cutting."):
            self.assertEqual(self.relations(text), set())
        self.assertNotIn(("hammer", "HasA", "handle"),
                         self.relations("Hammers consist of a head or a handle."))
        self.assertNotIn(("hammer", "HasA", "handle"),
                         self.relations("Hammers consist of a head; a handle is nearby."))
