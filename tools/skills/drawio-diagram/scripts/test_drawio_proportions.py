#!/usr/bin/env python3
"""Regression tests for advisory draw.io whitespace measurements."""

import unittest

from drawio_proportions import measure_proportions


class ProportionTests(unittest.TestCase):
    def test_straight_connector_does_not_hide_internal_vertical_gap(self):
        frame = {'id': 'videoCore', 'box': (0, 0, 700, 800), 'contentTop': 80}
        children = [
            {'id': 'server', 'parent': 'videoCore', 'box': (240, 100, 450, 210)},
            {'id': 'library', 'parent': 'videoCore', 'box': (240, 700, 450, 770), 'contentTop': 732},
        ]
        track = {'source': 'server', 'target': 'library', 'points': [(345, 210), (345, 700)]}
        result = measure_proportions(nodes=children[:1], containers=[frame, children[1]], edges=[track])
        notice = next(item for item in result['notices'] if item['code'] == 'container-excess-gap')
        self.assertEqual(notice['id'], 'videoCore')
        self.assertEqual(notice['gaps'], [
            {'axis': 'vertical', 'start': 210, 'end': 700, 'size': 490, 'side': None}
        ])

    def test_transverse_bend_label_and_clearance_preserve_routing_bands(self):
        frame = {'id': 'frame', 'box': (0, 0, 450, 800), 'contentTop': 80}
        node = {'id': 'node', 'parent': 'frame', 'box': (150, 600, 350, 740)}
        track = {'points': [(10, 10), (10, 260), (250, 260), (250, 600)], 'strokeWidth': 2}
        label = (280, 420, 400, 460)
        outside = (-200, 110, -10, 590)
        result = measure_proportions(nodes=[node], containers=[frame], edges=[track], labels=[label, outside])
        container = result['containers'][0]
        self.assertEqual(container['childInsets']['top'], 520)
        self.assertEqual(container['unoccupiedInsets']['top'], 171)
        top_gaps = [gap for gap in container['gaps'] if gap['side'] == 'top']
        self.assertEqual([(gap['start'], gap['end']) for gap in top_gaps], [(80, 251), (269, 420), (460, 600)])

    def test_ports_adjust_only_the_reserved_axis_of_node_whitespace(self):
        node = {'id': 'device', 'box': (0, 0, 200, 200),
                'textBox': {'x1': 60, 'y1': 80, 'x2': 140, 'y2': 120}, 'fontSize': 27}
        track = {'source': 'device', 'points': [(0, 14), (0, 14), (-50, 14), (-50, 80)]}
        result = measure_proportions(nodes=[node], containers=[], edges=[track])
        self.assertEqual(result['nodes'][0]['textInsets'], {'top': 80, 'right': 60, 'bottom': 80, 'left': 60})
        self.assertEqual(result['nodes'][0]['unoccupiedInsets'], {'top': 6, 'right': 60, 'bottom': 80, 'left': 60})
        self.assertEqual(result['notices'][0]['sides'], ['bottom'])

    def test_missing_title_measurement_preserves_direct_child_dimensions(self):
        frame = {'id': 'frame', 'box': (50, 20, 350, 330), 'contentTop': 60}
        group = {'id': 'group', 'parent': 'frame', 'box': (80, 80, 320, 300)}
        node = {'id': 'node', 'parent': 'group', 'box': (150, 190, 250, 260)}
        result = measure_proportions(nodes=[node], containers=[frame, group])
        self.assertEqual(result['nodes'], [])
        self.assertEqual(len(result['containers']), 1)
        self.assertEqual(result['containers'][0]['childInsets'], {'top': 20, 'right': 30, 'bottom': 30, 'left': 30})
        self.assertEqual(result['notices'], [])


if __name__ == '__main__':
    unittest.main()
