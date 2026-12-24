"""Compact observations are facts, not formation loss scores."""
import unittest
from pvz_events import summarize_window


def giant(i,x,lane,freeze=0):
    return dict(id=i,x=x,lane=lane,freeze=freeze,hp=3000,state=0,type=23)


class Window(unittest.TestCase):
    def test_general_plant_observations(self):
        obs=dict(plants=[dict(id=7,type=0,row=1,col=2,hp=300,crushed=False),
                         dict(id=8,type=2,row=2,col=3,hp=300,crushed=False)],zombies=[])
        rows=[([1,None,[[7,289],[8,300]],0],None),([2,None,[[7,300]],0],None)]
        report=summarize_window(obs,rows,0,0)
        self.assertNotIn('core_and_shell_damage', report)
        changes=report['plant_changes']
        self.assertEqual([(p['id'],p['max_observed_hp_drop'],p['missing_tick']) for p in changes],
                         [(7,11,None),(8,0,2)])

    def test_targeted_shovel_with_shell(self):
        pea = dict(id=7, type=0, row=1, col=2, hp=300, crushed=False)
        shell = dict(pea, id=8, type=30, hp=4000)
        obs = dict(plants=[pea, shell], zombies=[])
        r = summarize_window(obs, [([1, None, [[8, 4000]], 0], 7)], 0, 1)
        self.assertEqual(r['explicit_plant_removals'][0]['id'], 7)
        self.assertEqual(r['explicit_shell_removals'], [])
        self.assertEqual(r['plant_changes'], [])

    def test_hammer_and_deliberate_removal(self):
        obs=dict(plants=[dict(id=5,type=30,row=2,col=2,hp=3460,crushed=False)],
                 zombies=[dict(giant(42,215,2),state=70)])
        rows=[([5307,[2,23,20,70],[[5,3436]],3],None),
              ([5307,[2,23,20,70],[],3],(2,2)),([5331,[2,23,0,1],[],3],None)]
        result=summarize_window(obs,rows,42,5306)
        self.assertEqual(result['plant_changes'][0]['max_observed_hp_drop'],24)
        self.assertEqual(result['explicit_shell_removals'][0]['hp_before'],3436)
        self.assertTrue(result['target']['hammer_at_parent'])
        self.assertEqual(result['target']['first_hammer_tick'],5306)
        self.assertEqual(result['target']['first_death_state_tick'],5331)


    def test_no_inferred_death_or_target_switch(self):
        obs = dict(plants=[], zombies=[giant(4, 300, 1)])
        gone = [([12, None, [], 1], None)]
        t = summarize_window(obs, gone, 4, 11)['target']
        self.assertEqual(t['outcome'], 'disappeared_unknown')
        self.assertIsNone(t['damage_source'])
        with self.assertRaises(ValueError):
            summarize_window(obs, gone + [([13, [1,23,100,70], [], 1], None)], 4, 11)
        with self.assertRaises(ValueError):
            summarize_window(obs, [], 5, 11)
        with self.assertRaises(ValueError):
            summarize_window(obs, gone, 4, 13)

    def test_generic_target_has_no_giant_rule(self):
        obs = dict(plants=[], zombies=[dict(giant(4, 300, 1), type=0, state=70)])
        self.assertIsNone(summarize_window(obs, [], 4, 1)['target']['first_hammer_tick'])
