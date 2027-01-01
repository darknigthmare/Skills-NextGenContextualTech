import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"nextgen-contextual-tech/scripts"))
from context_routes import infer, routes
from report import report, brief, FOCUS


class ContextTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)

    def write(self, name, data):
        p=self.root/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(data,encoding="utf-8")

    def test_combine_french_and_manifest(self):
        self.write("README.md","Monde ouvert photoréaliste. Exploration de Marseille avec GPS et cartographie.\n1000 PNJ")
        self.write("package.json", json.dumps({"dependencies":{"three":"1","vite":"3"}}))
        actual=report(self.root)
        self.assertEqual(set(actual["context"]["profiles"]),{"web","geospatial","open-world"})
        self.assertEqual(actual["inference"]["context_signals"]["density"]["term"],"1000 pnj")
        self.assertIn("earth-centralisations",{r["role"] for r in actual["routing"]})
        self.assertFalse(actual["context"]["declared_capabilities"])

    def test_2d_and_3d(self):
        self.write("BIBLE.md","Combat 2D en pixel art, combos, quêtes et dialogues.")
        actual=report(self.root)
        roles={r["role"] for r in actual["routing"]}
        self.assertIn("agent-sprite-forge",roles)
        self.assertIn("quest-storymakers",roles)
        self.assertNotIn("img2threejs",roles)
        self.assertNotIn("mesh-shaders",{r["technology"] for r in actual["recommendations"]})
        self.write("assets/prop.glb","x")
        actual=report(self.root)
        self.assertIn("img2threejs",{r["role"] for r in actual["routing"]})

    def test_no_context(self):
        self.write("main.js","// FPS: 60")
        self.write("tests/test.js","// webgl and open world and WebXR")
        self.write(".agents/skills/anything/SKILL.md","open world")
        self.assertEqual(report(self.root)["recommendations"],[])
        self.assertGreater(len(report(self.root,auto=False)["recommendations"]),100)

    def test_local_server_is_not_multiplayer(self):
        self.write("README.md","Prototype solo en vue subjective avec cockpit. Aucun serveur requis. Guide du joueur.")
        result=infer(self.root)
        self.assertNotIn("multiplayer",result["profiles"])
        self.assertIn("fps-tps",result["profiles"])

    def test_non_game(self):
        self.write("package.json",json.dumps({"description":"Gestion de dépenses et objectifs","scripts":{"test":"run racing game"}}))
        actual=report(self.root)
        self.assertEqual(actual["context"]["profiles"],["general-app"])
        self.assertFalse(actual["routing"])

    def test_focused_queue(self):
        actual=report(self.root,profiles=["open-world"],blocked=["asset-lifetime"])
        summary=brief(actual,3,"gpu")
        self.assertIn("predictive-streaming",summary["blocked"])
        self.assertEqual(len(summary["recommendations"]),3)
        self.assertEqual(summary["recommendations"][0]["technology"],"frustum-culling")
        self.assertGreater(summary["more_for_review"],0)
        self.assertFalse(any(row["status"]=="blocked" for row in summary["recommendations"]))
        with self.assertRaises(ValueError):
            brief(actual,0)
        self.assertTrue(set(sum(FOCUS.values(),[])) <= {row["technology"] for row in actual["candidates"]})

    def test_earth_does_not_recommend_itself(self):
        dest=self.root/"earth-centralisations"
        dest.mkdir()
        result=report(dest,profiles=["geospatial"])
        self.assertEqual(result["routing"][-1]["status"],"current_project")

    def test_modes(self):
        cases={"temporal-gameplay":"Voyage temporel","web":"WebGL2","fps-tps":"First Person Shooter",
               "2d-world":"Metroidvania","city-builder-rts":"City Builder","racing":"Jeu de course",
               "geospatial":"OpenStreetMap","open-world":"Monde ouvert","horde-survival":"Hordes de zombies",
               "multiplayer":"Multijoueur","mobile":"Jeu mobile","vr-xr":"OpenXR",
               "general-app":"Application web","fighting-2d":"Combat 2D"}
        for k,v in cases.items():
            with self.subTest(v=v):
                self.write("BIBLE.md",v)
                self.assertIn(k,infer(self.root)["profiles"])

    def test_disagreeing_guides(self):
        self.write(".agents/skills/gamefactory-3a/SKILL.md","A")
        self.write(".claude/skills/gamefactory-3a/SKILL.md","B")
        self.write("README.md","2D fighter")
        result=report(self.root, profiles=["open-world"])
        self.assertEqual(result["context"]["selection"],"explicit")
        self.assertEqual(result["context"]["profiles"],["open-world"])
        self.assertEqual(result["routing"][0]["status"],"review_conflict")

    def test_links_and_limits(self):
        self.write("README.md","Open world")
        self.assertTrue(infer(self.root,max_total_bytes=2)["scope"]["limited"])
        (self.root/".claude").symlink_to(self.root)
        self.write("skills/gamefactory-3a/SKILL.md","A")
        result=report(self.root)
        self.assertEqual(result["routing"][0]["paths"],["skills/gamefactory-3a/SKILL.md"])




class LinkTests(unittest.TestCase):
    def test_nested_resources_with_punctuation(self):
        from validate_skill import validate
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"test-router"
            (root/"assets/runtime").mkdir(parents=True)
            file=root/"assets/runtime/first.mjs"
            file.write_text("export const n=1")
            (root/"SKILL.md").write_text("---\nname: test-router\ndescription: Check files\n---\nRead assets/runtime/first.mjs.")
            self.assertEqual(validate(root),[])
            file.unlink()
            self.assertIn("Missing resource: assets/runtime/first.mjs",validate(root))


if __name__=="__main__":
    unittest.main()
