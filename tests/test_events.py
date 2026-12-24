"""Rule tests and two optional integrations with the public Reader fixtures."""
from dataclasses import replace
import os
from pathlib import Path
import tempfile
import unittest

from pvz_control.trajectory import FrameRef, Recording, Writer
from pvz_events import RULE_VERSION, analyze, summarize_window


SAMPLES = Path(os.environ.get('PVZ_SAMPLE_DIR', Path(__file__).resolve().parents[2]
                              / 'pvz-api' / 'tests' / 'fixtures' / 'trajectory'))


@unittest.skipUnless('PVZ_SAMPLE_DIR' in os.environ or SAMPLES.is_dir(),
                     'set PVZ_SAMPLE_DIR to the published trajectory fixtures')
class PublicRecordings(unittest.TestCase):
    def test_real_clock_cards_and_ice(self):
        record = Recording.open(SAMPLES / 'recovery.pvz')
        branch = record.branch('b1')
        report = analyze(branch, target=3758686208)
        self.assertEqual(report.events, analyze(branch, target=3758686208).events)
        self.assertTrue(all(e.rule_version == RULE_VERSION and e.branch_id == 'b1'
                            and e.evidence for e in report.events))
        waves = {e.data['wave']: e.tick for e in report.events if e.kind == 'wave_start'}
        self.assertEqual(waves[3] - waves[2], 1539)
        jump = next(e for e in report.events if e.kind == 'refresh_jump')
        self.assertEqual([record.frame(ref).state['refresh'] for ref in jump.evidence], [1440, 200])
        self.assertEqual(jump.evidence[-1], FrameRef('recover02', 's42', 100))
        self.assertEqual([(e.kind, e.tick) for e in report.events if e.data.get('slot') == 1],
                         [('plant', 1281), ('card_full', 6281), ('card_usable', 6282), ('plant', 6976)])
        ready, placed = [e for e in report.events if e.data.get('slot') == 1
                         and e.kind in ('card_usable', 'plant') and e.tick > 1281]
        self.assertEqual(placed.tick - ready.tick, 694)
        self.assertEqual([record.frame(e.evidence[-1]).tick for e in (ready, placed)],
                         [6282, 6976])
        ice = next(e for e in report.events if e.tick == 4696 and e.kind == 'plant')
        change = next(e for e in report.events if e.kind == 'transform')
        effect = next(e for e in report.events if e.tick == 5116 and e.kind == 'ice_effect')
        self.assertEqual((ice.data['type'], change.tick, change.data['type']), (48, 5016, 14))
        self.assertEqual(ice.data['id'], change.data['from_id'])
        self.assertNotEqual(ice.data['id'], effect.data['id'])
        self.assertEqual((effect.data['id'], effect.source), (change.data['id'], 'inferred'))
        self.assertEqual([(e.kind, e.data['start_tick'], e.data['end_tick']) for e in report.events
                          if e.kind.endswith('_interval')],
                         [('freeze_interval', 5116, 5543), ('freeze_interval', 7076, 7382),
                          ('slow_interval', 5116, 9074)])

    def test_real_control_gap(self):
        branch = Recording.open(SAMPLES / 'recovery.pvz').branch('b1')

        class Masked:
            branch_id = branch.branch_id
            coverage = branch.coverage

            def frames(self, start):
                for frame in branch.frames(start=start):
                    if 5200 <= frame.tick <= 5202:
                        state = dict(frame.state)
                        del state['zombies']
                        frame = replace(frame, state=state)
                    yield frame

        report = analyze(Masked(), target=3758686208)
        self.assertEqual({e.tick for e in report.events if e.kind == 'gap'}, {5200, 5201, 5202})
        for kind, end in [('freeze_interval', 5543), ('slow_interval', 9074)]:
            spans = [(e.data['start_tick'], e.data['end_tick'])
                     for e in report.events if e.kind == kind]
            self.assertEqual(spans[:2], [(5116, 5199), (5203, end)])

    def test_hammer_does_not_imply_hit(self):
        record = Recording.open(SAMPLES / 'hammer.pvz')
        for name in ('keep', 'shovel'):
            branch = record.branch(name)
            report = analyze(branch, target=3749380103, start=branch.parent)
            again = analyze(branch, target=3749380103, start=branch.parent)
            self.assertEqual(report.events, again.events)
            for event in report.events:
                self.assertEqual(event.as_dict()['rule_version'], RULE_VERSION)
                self.assertEqual(record.frame(event.evidence[-1]).tick, event.tick)
            self.assertEqual(report.status('hammer_hit'), 'not_collected')
            self.assertEqual(report.status('damage_source'), 'not_collected')
            self.assertEqual(report.status('hammer_observed'), 'confirmed')
            hammer = next(e for e in report.events if e.kind == 'hammer_observed')
            self.assertTrue(hammer.data['at_start'])
            self.assertEqual((hammer.tick, hammer.evidence), (5306, (branch.parent,)))
            self.assertEqual([e.tick for e in report.events if e.kind == 'death_observed'], [5331])
            changes = [e.data['before'] - e.data['after'] for e in report.events
                       if e.kind == 'hp_change' and e.data['type'] == 30]
            removals = [e.data['hp_before'] for e in report.events if e.kind == 'shovel']
            self.assertEqual((sum(changes), removals), (24, []) if name == 'keep' else (0, [3460]))
            frames = iter(branch.frames(start=branch.parent))
            parent = next(frames)
            rows = []
            for frame in frames:
                item = next(([z['lane'], z['type'], z['hp'], z['state']]
                             for z in frame.state['zombies'] if z['id'] == 3749380103), None)
                plants = [[p['id'], p['hp']] for p in frame.state['plants'] if not p['crushed']]
                cell = ((frame.params['row'], frame.params['col'])
                        if frame.op == 'commit.shovel-shell' else None)
                rows.append(([frame.tick, item, plants, frame.state['wave']], cell))
            summary = summarize_window(parent.state, rows, 3749380103, parent.tick)
            self.assertEqual(summary['rule_version'], RULE_VERSION)
            target = summary['target']
            self.assertTrue(target['hammer_at_parent'])
            self.assertEqual((target['first_hammer_tick'], target['first_death_state_tick']),
                             (5306, 5331))
            self.assertIsNone(target['damage_source'])
            self.assertEqual([(p['id'], p['max_observed_hp_drop'])
                              for p in summary['plant_changes'] if p['type'] == 30],
                             [(3697541123, 24)] if name == 'keep' else [])
            self.assertEqual([(p['id'], p['hp_before'], p['tick'])
                              for p in summary['explicit_shell_removals']],
                             [] if name == 'keep' else [(3697541123, 3460, 5306)])
        self.assertEqual(analyze(branch, target=999).status('death_observed'), 'not_collected')


class Interpretations(unittest.TestCase):
    def _record(self, states, *, fields, channels=()):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'test.pvz'
            with Writer(path, record_id='synthetic', build={'test': 1}, root={'id': 1},
                        coverage=dict(state=fields, events=list(channels))) as w:
                w.branch('test')
                w.append('test', 'initial', op='root', frames=[states[0]])
                w.append('test', 'run', op='advance', params={'ticks': len(states)-1},
                         executed_ticks=len(states)-1, frames=states[1:])
            return Recording.open(path).branch('test')

    def test_shovel_requires_matching_action_and_disappearance(self):
        pea = dict(id=12, type=0, hp=300, row=2, col=1, crushed=False)
        shell = dict(pea, id=13, type=30, hp=4000)
        history = self._record([dict(tick=1, state=dict(plants=[pea, shell])),
                                dict(tick=2, state=dict(plants=[shell]))], fields=['plants'])
        before, after = history.frames()

        class View:
            branch_id = history.branch_id
            coverage = history.coverage

            def frames(self, start):
                yield before
                yield replace(after, tick=before.tick, op='commit.shovel',
                              params={'plant_id': target_id})

        for target_id, expected in [(12, 'shovel'), (13, 'plant_disappeared')]:
            report = analyze(View())
            self.assertEqual([e.kind for e in report.events], [expected])
            self.assertEqual(report.events[0].data['id'], 12)
            self.assertEqual(report.status('damage_source'), 'not_collected')

    def test_hammer_at_start_cannot_establish_hit(self):
        giant = dict(id=7, type=23, state=70, hp=20, lane=2, freeze=0, slow=0)
        rows = [dict(tick=10, state={'zombies': [giant]}),
                dict(tick=11, state={'zombies': [dict(giant, state=1, hp=0)]})]
        branch = self._record(rows, fields=['zombies'])
        report = analyze(branch, target=7)
        self.assertEqual([e.kind for e in report.events], ['hammer_observed', 'death_observed'])
        self.assertTrue(report.events[0].data['at_start'])
        self.assertEqual(report.events[1].evidence[-1], branch.tip)
        self.assertEqual(report.status('hammer_hit'), 'not_collected')
        self.assertEqual(report.status('damage_source'), 'not_collected')
        self.assertEqual(report.events[0].as_dict()['rule_version'], RULE_VERSION)

    def test_sampling_gap_splits_both_intervals(self):
        zombie = dict(id=7, type=23, state=0, hp=5, lane=1, freeze=10, slow=20)
        rows = [dict(tick=t, state={} if t in (3, 4) else {'zombies': [zombie]})
                for t in range(1, 7)]
        branch = self._record(rows, fields=['zombies'])
        report = analyze(branch, target=7)
        for kind in ('freeze_interval', 'slow_interval'):
            self.assertEqual([(e.data['start_tick'], e.data['end_tick']) for e in report.events
                              if e.kind == kind], [(1, 2), (5, 6)])
        self.assertEqual([e.tick for e in report.events if e.kind == 'gap'], [3, 4])
        self.assertEqual(report.status('hammer_observed'), 'gap')
        later = analyze(branch, target=7, start=FrameRef('synthetic', 'run', 4))
        self.assertEqual(later.status('hammer_observed'), 'excluded')

    def test_native_coverage_and_target_identity(self):
        hit = dict(kind='hammer_hit', data={'attacker_id': 7, 'damage': 5})
        for flags, expected in [
            (dict(events=[hit]), 'confirmed'), (dict(events=[]), 'excluded'),
            (dict(events=[dict(kind='hammer_hit', data={})]), 'gap'),
            (dict(missing_events=['hammer_hit']), 'gap'),
        ]:
            with self.subTest(expected=expected):
                rows = [dict(tick=1, state={}, events=[]), dict(tick=2, state={}, **flags)]
                branch = self._record(rows, fields=[], channels=['hammer_hit'])
                report = analyze(branch, target=7)
                self.assertEqual(report.status('hammer_hit'), expected)
                if expected == 'confirmed':
                    self.assertEqual(report.events[0].source, 'native')
                    self.assertEqual(list(branch.events()), [(branch.tip, hit)])
                    self.assertEqual(analyze(branch, target=8).status('hammer_hit'), 'excluded')

    def test_disappearance_alone_does_not_prove_ice_effect(self):
        ice = dict(id=10, type=14, row=3, col=3, hp=300, crushed=False)
        rows = [dict(tick=1, state=dict(plants=[ice], zombies=[])),
                dict(tick=2, state=dict(plants=[], zombies=[]))]
        report = analyze(self._record(rows, fields=['plants', 'zombies']))
        self.assertEqual(report.status('plant_disappeared'), 'confirmed')
        self.assertEqual(report.status('ice_effect'), 'not_collected')


if __name__ == '__main__':
    unittest.main()
