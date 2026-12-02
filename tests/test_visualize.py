"""Tests for the self-contained HTML visualization."""

import json
import unittest

from meshtastic_sim.models import Node, RadioProfile, Scenario
from meshtastic_sim.simulation import simulate
from meshtastic_sim.visualize import render_html

DATA_MARKER = '<script id="scenario-data" type="application/json">'


def embedded_data(html: str) -> dict:
    body = html.split(DATA_MARKER, 1)[1].split("</script>", 1)[0]
    return json.loads(body)


def build_scenario() -> Scenario:
    return Scenario(
        radio=RadioProfile(frequency_mhz=868.0),
        hop_limit=1,
        nodes=(
            Node("a", 47.0, 9.0, 10.0, 0.0, -120.0),
            Node("b", 47.009, 9.0, 10.0, 0.0, -120.0),
            Node("c", 49.0, 9.0, 10.0, 0.0, -120.0),
        ),
    )


class VisualizeTests(unittest.TestCase):
    def test_embeds_report_data(self):
        scenario = build_scenario()
        data = embedded_data(render_html(scenario, simulate(scenario)))

        self.assertEqual([node["id"] for node in data["nodes"]], ["a", "b", "c"])
        self.assertEqual(len(data["links"]), 6)
        self.assertEqual(data["clusters"], [["a", "b"], ["c"]])
        self.assertEqual(set(data["reachability"]), {"a", "b", "c"})
        self.assertEqual(data["hop_limit"], 1)

    def test_link_connectivity_flags(self):
        scenario = build_scenario()
        data = embedded_data(render_html(scenario, simulate(scenario)))
        by_pair = {(link["tx"], link["rx"]): link for link in data["links"]}

        self.assertTrue(by_pair[("a", "b")]["connected"])
        self.assertFalse(by_pair[("a", "c")]["connected"])

    def test_selected_source(self):
        scenario = build_scenario()
        result = simulate(scenario)

        default = embedded_data(render_html(scenario, result))
        explicit = embedded_data(render_html(scenario, result, source="c"))
        self.assertEqual(default["selected_source"], "a")
        self.assertEqual(explicit["selected_source"], "c")

    def test_escapes_script_terminator(self):
        scenario = Scenario(
            radio=RadioProfile(frequency_mhz=868.0),
            hop_limit=0,
            nodes=(Node("</script><b>", 47.0, 9.0, 10.0, 0.0, -120.0),),
        )
        html = render_html(scenario, simulate(scenario))

        self.assertNotIn("</script><b>", html)
        self.assertEqual(
            embedded_data(html)["nodes"][0]["id"], "</script><b>"
        )


if __name__ == "__main__":
    unittest.main()
