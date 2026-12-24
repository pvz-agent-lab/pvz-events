"""Summarize public observation samples without connecting to a service."""
from .rules import RULE_VERSION, dying, hammering


def summarize_window(current, changes, target, start_tick):
    """Summarize an ordered window. Each entry is (record.project row, confirmed shovel).

    The caller provides the parent, the target ID used for every projection
    (0 means none), and an ordinary plant ID, shell cell, or None. These compact
    samples cannot establish damage attribution or replace a sealed trajectory.
    """
    initial = {p['id']: p for p in current['plants'] if not p['crushed']}
    low = {key: p['hp'] for key, p in initial.items()}
    previous = low.copy()
    missing, removed = {}, {}
    first = next((z for z in current['zombies'] if z['id'] == target), None) if target else None
    if target and not first:
        raise ValueError('target not at parent')
    last_hp = first['hp'] if first else None
    at_parent = bool(first and hammering(first['type'], first['state']))
    hammer = start_tick if at_parent else None
    death = start_tick if first and dying(first['state']) else None
    disappeared = None
    last_tick = start_tick

    for (tick, item, plants, _wave), shovel in changes:
        if tick < last_tick:
            raise ValueError('window out of order')
        last_tick = tick
        alive = dict(plants)
        if len(alive) != len(plants):
            raise ValueError('duplicate plant ID')
        for key, plant in initial.items():
            if key in removed or key in missing:
                if key in alive:
                    raise ValueError('ambiguous plant after disappearance')
                continue
            if key in alive:
                low[key] = min(low[key], alive[key])
            elif ((type(shovel) is int and shovel == key and plant['type'] != 30)
                  or (isinstance(shovel, (tuple, list)) and plant['type'] == 30
                      and (plant['row'], plant['col']) == tuple(shovel))):
                removed[key] = dict(tick=tick, id=key, row=plant['row'], col=plant['col'],
                                    hp_before=previous[key])
            else:
                missing[key] = tick
        previous = alive
        if not target:
            continue
        if item is None:
            if disappeared is None:
                disappeared = tick
            continue
        _lane, kind, last_hp, state = item
        if disappeared is not None or kind != first['type']:
            raise ValueError('ambiguous target after disappearance')
        if hammer is None and hammering(kind, state):
            hammer = tick
        if death is None and dying(state):
            death = tick

    changed = [dict(id=key, row=p['row'], col=p['col'], type=p['type'],
                    max_observed_hp_drop=p['hp'] - low[key], missing_tick=missing.get(key))
               for key, p in initial.items() if low[key] < p['hp'] or key in missing]
    subject = None
    if target:
        outcome = ('death_state_observed' if death is not None else
                   'disappeared_unknown' if disappeared is not None else
                   'alive_at_horizon' if last_hp > 0 else 'unknown')
        subject = dict(id=target, last_hp=last_hp, outcome=outcome, hammer_at_parent=at_parent,
                       first_hammer_tick=hammer, first_death_state_tick=death,
                       first_missing_tick=disappeared, damage_source=None)
    return dict(rule_version=RULE_VERSION, plant_changes=changed,
                explicit_shell_removals=[v for k, v in removed.items() if initial[k]['type'] == 30],
                explicit_plant_removals=[v for k, v in removed.items() if initial[k]['type'] != 30],
                target=subject)
