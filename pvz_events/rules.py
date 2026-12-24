"""Evidence-based observations. No game connection or formation-specific policy."""
from dataclasses import dataclass

from pvz_control.trajectory import FrameRef


RULE_VERSION = 'pvz-events/0.1.2'
_NEEDS = {
    'wave_start': {'wave', 'refresh'}, 'refresh_jump': {'wave', 'refresh'},
    'card_full': {'cards'}, 'card_usable': {'cards'}, 'plant': {'cards', 'plants'},
    'shovel': {'plants'}, 'hp_change': {'plants'}, 'plant_disappeared': {'plants'},
    'transform': {'plants'}, 'ice_effect': {'plants', 'zombies'},
    'hammer_observed': {'zombies'}, 'death_observed': {'zombies'},
    'freeze_interval': {'zombies'}, 'slow_interval': {'zombies'},
}
_TARGET_RULES = {'hammer_observed', 'death_observed', 'freeze_interval', 'slow_interval'}


@dataclass(frozen=True)
class Event:
    kind: str
    tick: int
    data: dict
    evidence: tuple[FrameRef, ...]
    source: str
    precision: str
    branch_id: str
    rule_version: str = RULE_VERSION

    def as_dict(self):
        return dict(kind=self.kind, tick=self.tick, data=self.data,
                    evidence=[ref.as_dict() for ref in self.evidence], source=self.source,
                    precision=self.precision, branch_id=self.branch_id, rule_version=self.rule_version)


class Report:
    def __init__(self, branch, target):
        coverage = branch.coverage()
        self.events = []
        self.target = target
        self.branch_id = branch.branch_id
        self._state = set(coverage['state'])
        self._native = set(coverage['events'])
        self._missing = set()
        self._seen_target = False

    def status(self, kind):
        """'excluded' is limited to the queried observation, inside the read window."""
        if any(event.kind == kind for event in self.events):
            return 'confirmed'
        if kind in self._native:
            return 'gap' if kind in self._missing else 'excluded'
        needs = _NEEDS.get(kind)
        if not needs or not needs <= self._state or kind in _TARGET_RULES and self.target is None:
            return 'not_collected'
        if needs & self._missing:
            return 'gap'
        if kind in _TARGET_RULES and not self._seen_target:
            return 'not_collected'
        # A missing signature cannot disprove the underlying effect or transformation.
        if kind in ('ice_effect', 'transform'):
            return 'not_collected'
        return 'excluded'

    def add(self, kind, frames, data, source='state', precision='boundary'):
        self.events.append(Event(kind, frames[-1].tick, data, tuple(f.ref for f in frames),
                                 source, precision, self.branch_id))


def _clock_and_cards(report, before, after):
    a, b = before.state, after.state
    pair = (before, after)
    if {'wave', 'refresh'} <= a.keys() and {'wave', 'refresh'} <= b.keys():
        if b['wave'] == a['wave'] + 1:
            report.add('wave_start', pair, dict(wave=b['wave'], refresh=b['refresh']))
        elif a['wave'] == b['wave'] and after.tick == before.tick + 1:
            if b['refresh'] > a['refresh'] or a['refresh'] - b['refresh'] > 1:
                report.add('refresh_jump', pair, dict(wave=b['wave'], before=a['refresh'],
                                                      after=b['refresh'], before_tick=before.tick))

    previous = {c['slot']: c for c in a.get('cards', ())}
    for card in b.get('cards', ()):
        old = previous.get(card['slot'])
        if not old or (old['type'], old['imitator']) != (card['type'], card['imitator']):
            continue
        key = dict(slot=card['slot'], type=card['type'], imitator=card['imitator'])
        if card['limit'] > 0 and old['counter'] < card['limit'] <= card['counter']:
            report.add('card_full', pair, key)
        if card['usable'] and not old['usable']:
            report.add('card_usable', pair, key)


def hammering(kind, state):
    """Observed phase only. This cannot establish a hit."""
    return kind in (23, 32) and state == 70


def dying(state):
    return state in (1, 2, 3)


def _new_freezes(before, after):
    old = {z['id']: z['freeze'] for z in before.state.get('zombies', ())}
    return [z['id'] for z in after.state.get('zombies', ())
            if z['hp'] > 0 and not dying(z['state'])
            and z['id'] in old and z['freeze'] > old[z['id']]]


def _plants(report, before, after):
    pair = (before, after)
    if 'plants' not in before.state or 'plants' not in after.state:
        return
    old = {p['id']: p for p in before.state['plants'] if not p['crushed']}
    now = {p['id']: p for p in after.state['plants'] if not p['crushed']}
    added = [p for k, p in now.items() if k not in old]
    if after.op == 'commit.plant':
        args = after.params
        card = next((c for c in before.state.get('cards', ()) if c['slot'] == args['slot']), None)
        if card:
            matches = [p for p in added if p['row'] == args['row'] and p['col'] == args['col']
                       and p['type'] == card['type']]
            report.add('plant', pair, dict(slot=args['slot'], row=args['row'], col=args['col'],
                                          type=card['type'], imitator=card['imitator'],
                                          id=matches[0]['id'] if len(matches) == 1 else None), 'action')
    for key, p in old.items():
        info = dict(id=key, row=p['row'], col=p['col'], type=p['type'])
        if key in now:
            if p['hp'] != now[key]['hp']:
                report.add('hp_change', pair, dict(info, before=p['hp'], after=now[key]['hp']))
            continue
        if after.op == 'commit.shovel' and after.params.get('plant_id') == key:
            report.add('shovel', pair, dict(info, hp_before=p['hp']), 'action')
            continue
        if (after.op == 'commit.shovel-shell' and p['type'] == 30
                and (p['row'], p['col']) == (after.params['row'], after.params['col'])):
            report.add('shovel', pair, dict(info, hp_before=p['hp']), 'action')
            continue
        if p['type'] == 48 and after.op == 'advance':
            matches = [q for q in added if (q['row'], q['col']) == (p['row'], p['col'])]
            if len(matches) == 1:
                q = matches[0]
                report.add('transform', pair, dict(info, from_id=key, id=q['id'], type=q['type']),
                           'inferred')
                continue
        report.add('plant_disappeared', pair, info)
        if p['type'] == 14 and after.op == 'advance':
            frozen = _new_freezes(before, after)
            if frozen:
                report.add('ice_effect', pair, dict(info, frozen_ids=frozen), 'inferred')


def _zombie(frame, target):
    return next((z for z in frame.state.get('zombies', ()) if z['id'] == target), None)


def _observe_target(report, before, frame, intervals):
    target = report.target
    current = _zombie(frame, target)
    old = _zombie(before, target) if before else None
    for field in ('freeze', 'slow'):
        if current and current[field] > 0:
            intervals.setdefault(field, frame)
        elif field in intervals:
            _close_interval(report, field, intervals.pop(field), before)
    if not current:
        return
    report._seen_target = True
    for kind, matches in (('hammer_observed', lambda z: hammering(z['type'], z['state'])),
                          ('death_observed', lambda z: dying(z['state']))):
        if matches(current) and (not old or not matches(old)):
            evidence = (before, frame) if old else (frame,)
            report.add(kind, evidence, dict(id=target, at_start=before is None), precision='observed')


def _close_interval(report, field, first, last):
    data = dict(id=report.target, start_tick=first.tick, end_tick=last.tick)
    report.add(field + '_interval', (first, last), data, precision='observed_interval')


def analyze(branch, target=None, start=None):
    """Read the start state and subsequent operations. Never infer across a missing sample."""
    report = Report(branch, target)
    intervals = {}
    before = None
    for frame in branch.frames(start=start):
        if target is not None:
            _observe_target(report, before, frame, intervals)
        missing = (report._state - frame.state.keys()) | set(frame.missing_events)
        if before is not None:
            for native in frame.events:
                data = native['data']
                subject = data.get('attacker_id', data.get('id'))
                if target is None or subject == target:
                    report.add(native['kind'], (frame,), data, 'native')
                elif subject is None:
                    missing.add(native['kind'])
        if missing:
            report._missing.update(missing)
            report.add('gap', (frame,), dict(fields=sorted(missing)), 'coverage')
        if before is not None:
            _clock_and_cards(report, before, frame)
            _plants(report, before, frame)
        before = frame
    for field, first in intervals.items():
        _close_interval(report, field, first, before)
    return report
