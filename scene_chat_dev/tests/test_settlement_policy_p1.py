"""P1 结算策略 v2 回归：同意态派生、同意态×强度矩阵、rank 分级 AFFECTION_01、
3 回合窗口与冷却、修复窗口（暴跌回升 / 尊重边界_修复）、标签预算与证据等级、强逼胁迫改名。
"""
import copy
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import round_runtime as rr
import save_store
import story_progression as sp

SU = '苏婉青'


def _touch(rank=2, outcome='confirmed', mi=1, **kw):
    row = dict(kind='touch', heroine=SU, initiator='徐志北', occurred=outcome == 'confirmed',
               result=outcome, rank=rank, message_index=mi, offset=0, evidence='触摸证据')
    row.update(kw)
    return row


def _stop(mi=3, boundary=True):
    return dict(kind='stop', heroine=SU, initiator=SU, occurred=True, result='stopped',
                boundary=boundary, message_index=mi, offset=0, evidence='她叫停')


def _dialogue(text):
    return {'kind': 'dialogue', 'speaker': SU, 'text': text}


class ConsentSignalTests(unittest.TestCase):
    def test_01_yes_no_hedge(self):
        self.assertEqual(ic.consent_dialogue_signal([_dialogue('可以，继续吧。')], SU), 'yes')
        self.assertEqual(ic.consent_dialogue_signal([_dialogue('不要，别碰我。')], SU), 'no')
        self.assertEqual(ic.consent_dialogue_signal([_dialogue('可以吗？')], SU), '')
        self.assertEqual(ic.consent_dialogue_signal([_dialogue('她说可以。')], SU), '')
        self.assertEqual(ic.consent_dialogue_signal([_dialogue('上次你也是这样。')], SU), '')
        self.assertEqual(ic.consent_dialogue_signal([_dialogue('别停。')], SU), 'yes')
        self.assertEqual(ic.consent_dialogue_signal([_dialogue('我不愿意。')], SU), 'no')
        # 旁人说话不算
        self.assertEqual(ic.consent_dialogue_signal([{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '可以。'}], SU), '')


class ConsentStateTests(unittest.TestCase):
    def _engine(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='tmp_consent-')
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / 'txt文件').symlink_to(ROOT / 'txt文件', target_is_directory=True)
        (root / 'injection_core.py').symlink_to(ROOT / 'injection_core.py')
        return rr._engine(root, root), root

    def _state(self, **intimate):
        st = save_store.default_state()
        st['intimate'].update(intimate)
        return st

    def _derive(self, engine, facts, messages, initiated=(), state=None, aff=None, yes_claims=None):
        grouped = {g: {} for g in engine._load_event_registry()['groups']}
        if aff:
            grouped['affection_events'][SU] = list(aff)
        return sp._derive_consent_states(engine, facts, messages, {SU}, initiated, state or self._state(), grouped,
                                         yes_claims=yes_claims)

    def test_01_priority_chain(self):
        engine, _ = self._engine()
        out = self._derive(engine, [_touch()], [], initiated=[SU])
        self.assertEqual(out[SU]['state'], '清醒主动')
        out = self._derive(engine, [_touch()], [_dialogue('可以，来吧。')])
        self.assertEqual(out[SU]['state'], '明确应允')
        out = self._derive(engine, [_touch()], [])
        self.assertEqual(out[SU]['state'], '含混承受')
        out = self._derive(engine, [_touch()], [_dialogue('不要，别碰。')])
        self.assertEqual(out[SU]['state'], '口头拒绝')
        out = self._derive(engine, [_touch(), _stop(), _touch(outcome='blocked', rank=3, mi=5)], [])
        self.assertEqual(out[SU]['state'], '叫停推开')
        self.assertEqual(out[SU]['blocked_rank'], 3)
        out = self._derive(engine, [_touch()], [], aff=[ic._event_tag('AFFECTION_02')])
        self.assertEqual(out[SU]['state'], '胁迫_重大利害')
        # Option A: mild tipsy (tipsy_turns=1) is NOT blackout; heavy drunk (tipsy=3 + wine buff + sta<35) IS 无意识_断电
        st_mild = self._state(tipsy_turns={SU: 1})
        out_mild = self._derive(engine, [_touch()], [], state=st_mild)
        self.assertEqual(out_mild[SU]['state'], '含混承受')
        st_ud = self._state(tipsy_turns={SU: 3})
        st_ud['panels'][SU]['体力'] = 30
        st_ud['buffs']['actors'][SU] = [{'name': '窖藏冰酒', 'modifier': 'wine', 'domain': 'sensual', 'tier': 'L2', 'turns': 2}]
        out = self._derive(engine, [_touch()], [], state=st_ud)
        self.assertEqual(out[SU]['state'], '无意识_断电')

    def test_02_no_touch_no_consent(self):
        engine, _ = self._engine()
        self.assertEqual(self._derive(engine, [], [_dialogue('可以。')]), {})

    def test_03_unconscious_needs_no_her_voice(self):
        engine, _ = self._engine()
        st_ud = self._state(tipsy_turns={SU: 1})
        out = self._derive(engine, [_touch()], [_dialogue('放开我。')], state=st_ud)
        self.assertNotEqual(out[SU]['state'], '无意识_断电', '她还能开口就不算断电')


    def test_04_submodel_yes_claim_needs_her_dialogue(self):
        engine, _ = self._engine()
        msgs = [_dialogue('嗯……你轻一点，别弄疼我。')]
        out = self._derive(engine, [_touch()], msgs, yes_claims={SU: '嗯……你轻一点'})
        self.assertEqual(out[SU]['state'], '明确应允')
        self.assertTrue(out[SU].get('claimed'))
        # 证据不是她的台词 → 丢弃
        out = self._derive(engine, [_touch()], msgs, yes_claims={SU: '他走过来'})
        self.assertEqual(out[SU]['state'], '含混承受')
        self.assertNotIn('claimed', out[SU])
        # 叫停优先于补报
        out = self._derive(engine, [_touch(), _stop()], msgs, yes_claims={SU: '嗯……你轻一点'})
        self.assertEqual(out[SU]['state'], '叫停推开')
        # 反问不算应允
        out = self._derive(engine, [_touch()], [_dialogue('可以吗？')], yes_claims={SU: '可以吗'})
        self.assertEqual(out[SU]['state'], '含混承受')
        # 旁人台词不算
        out = self._derive(engine, [_touch()], [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '嗯……你轻一点'}],
                           yes_claims={SU: '嗯……你轻一点'})
        self.assertEqual(out[SU]['state'], '含混承受')


class _Workspace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='tmp_settle_p1-')
        self.root = Path(self.tmp.name)
        (self.root / 'txt文件').symlink_to(ROOT / 'txt文件', target_is_directory=True)
        (self.root / 'injection_core.py').symlink_to(ROOT / 'injection_core.py')
        self.prev = (ic.BASE_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        ic.BASE_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE = self.prev
        self.tmp.cleanup()

    def _bind(self):
        ic.BASE_DIR = str(self.root)
        ic.MEMORY_FILE = str(self.root / save_store.RENDERED_MEMORY_PATH)
        ic.ITEM_FILE = str(self.root / save_store.RENDERED_ITEMS_PATH)
        ic.DATA_JSON_FILE = str(self.root / 'data.json')

    def _aff(self, panel=None, shame_tag=None, aff_tag=None, *, consent=None, hist=None,
             round_no=10, notes=None, extra_aff=(), consensual_out=None):
        st = save_store.default_state()
        st['panels'][SU].update(panel or {'好感': 16, '羞耻': 85, '堕落': 20, '欲望': 13})
        if hist is not None:
            st['npc_mind'][SU]['aff_hist'] = hist
        save_store.save_bundle(self.root, st, save_store.default_layers())
        self._bind()
        aff = {SU: list(extra_aff)} if extra_aff else {}
        if aff_tag:
            aff.setdefault(SU, []).append(aff_tag)
        shame = {SU: [shame_tag]} if shame_tag else {}
        before = st['panels'][SU]['好感']
        res = ic.process_affection_system(
            aff, shame, ic.MEMORY_FILE, settlement_policy='v2',
            resentment_map={SU: 0}, privacy='locked_private', active_cast=[SU],
            calc_notes_out=notes, consent_map={SU: consent} if consent else None,
            aff_hist_map={SU: hist or []}, current_round=round_no,
            consensual_out=consensual_out,
        )
        return res.get(SU, before) - before


class ConsentMatrixTests(_Workspace):
    def test_01_permissive_consent_never_penalizes_c(self):
        for lbl in (ic.CONSENT_ACTIVE, ic.CONSENT_YES, ic.CONSENT_AMBIGUOUS):
            for n in (1, 2, 3, 4):
                d = self._aff(shame_tag=ic._event_tag(f'SHAME_{n:02d}'), consent={'state': lbl, 'blocked_rank': 0})
                self.assertEqual(d, 0, f'{lbl} C{n} 不应扣好感')

    def test_02_verbal_no_and_stop_matrix(self):
        for lbl in (ic.CONSENT_VERBAL_NO, ic.CONSENT_STOP):
            got = [self._aff(shame_tag=ic._event_tag(f'SHAME_{n:02d}'), consent={'state': lbl, 'blocked_rank': 0})
                   for n in (1, 2, 3, 4)]
            self.assertEqual(got, [-1, -3, -4, -6], lbl)

    def test_03_coerced_and_unconscious_matrix(self):
        got = [self._aff(shame_tag=ic._event_tag(f'SHAME_{n:02d}'), consent={'state': ic.CONSENT_COERCED, 'blocked_rank': 0})
               for n in (1, 2, 3, 4)]
        self.assertEqual(got, [-4, -6, -6, -8])
        got = [self._aff(shame_tag=ic._event_tag(f'SHAME_{n:02d}'), consent={'state': ic.CONSENT_UNCONSCIOUS, 'blocked_rank': 0})
               for n in (1, 2, 3, 4)]
        self.assertEqual(got, [-4, -6, -8, -8])

    def test_04_high_affection_branch_unchanged_with_consent(self):
        d = self._aff(panel={'好感': 82, '羞耻': 85, '堕落': 20},
                      shame_tag=ic._event_tag('SHAME_02'), consent={'state': ic.CONSENT_VERBAL_NO, 'blocked_rank': 0})
        self.assertEqual(d, -2)

    def test_05_affection_01_rank_graded(self):
        for rank, want in ((1, -1), (2, -3), (3, -4), (4, -6)):
            d = self._aff(panel={'好感': 82, '羞耻': 85, '堕落': 20},
                          aff_tag=ic._event_tag('AFFECTION_01'),
                          consent={'state': ic.CONSENT_STOP, 'blocked_rank': rank})
            self.assertEqual(d, want, f'rank {rank}')
        d = self._aff(panel={'好感': 82, '羞耻': 85, '堕落': 20},
                      aff_tag=ic._event_tag('AFFECTION_01'), consent={'state': ic.CONSENT_STOP, 'blocked_rank': 0})
        self.assertEqual(d, -3)

    def test_06_window_cap_10(self):
        hist = [{'round': 8, 'delta': -6, 'tags': []}, {'round': 9, 'delta': -4, 'tags': []}]
        d = self._aff(shame_tag=ic._event_tag('SHAME_03'), consent={'state': ic.CONSENT_VERBAL_NO, 'blocked_rank': 0},
                      hist=hist, round_no=10)
        self.assertEqual(d, 0, '前两轮已损 10，窗口用尽')
        hist2 = [{'round': 9, 'delta': -6, 'tags': []}]
        d = self._aff(shame_tag=ic._event_tag('SHAME_04'), consent={'state': ic.CONSENT_VERBAL_NO, 'blocked_rank': 0},
                      hist=hist2, round_no=10)
        self.assertEqual(d, -4, '窗口余 4：C重 6 截断为 4')
        # 超出 3 回合窗口的旧账不计
        hist3 = [{'round': 6, 'delta': -10, 'tags': []}]
        d = self._aff(shame_tag=ic._event_tag('SHAME_02'), consent={'state': ic.CONSENT_VERBAL_NO, 'blocked_rank': 0},
                      hist=hist3, round_no=10)
        self.assertEqual(d, -3)

    def test_07_aff02_and_heavy_cooldown(self):
        aff02 = ic._event_tag('AFFECTION_02')
        hist = [{'round': 9, 'delta': -3, 'tags': [aff02]}]
        d = self._aff(panel={'好感': 82, '羞耻': 85, '堕落': 20}, aff_tag=aff02, hist=hist, round_no=10)
        self.assertEqual(d, -3, '强逼胁迫 3 回合内二次触发降为阻止侵犯档')
        hist_h = [{'round': 9, 'delta': -6, 'tags': [ic._event_tag('SHAME_04')]}]
        d = self._aff(shame_tag=ic._event_tag('SHAME_04'), consent={'state': ic.CONSENT_VERBAL_NO, 'blocked_rank': 0},
                      hist=hist_h, round_no=10)
        self.assertEqual(d, -4, 'C重 2 回合冷却按深度档')


class PositiveSettlementTests(_Workspace):
    def test_01_affection_13_adds_three(self):
        d = self._aff(extra_aff=[ic._event_tag('AFFECTION_13')])
        self.assertEqual(d, 3, '尊重边界_修复 +3')

    def test_02_affection_07_adds_two(self):
        d = self._aff(extra_aff=[ic._event_tag('AFFECTION_07')])
        self.assertEqual(d, 2, '暴跌回升_恢复中 +2')


class DepravityPathTests(_Workspace):
    def test_01_path_c_low_affection_bonus(self):
        out = set()
        d = self._aff(panel={'好感': 16, '羞耻': 85, '堕落': 20, '欲望': 20},
                      shame_tag=ic._event_tag('SHAME_02'),
                      consent={'state': ic.CONSENT_YES, 'blocked_rank': 0}, consensual_out=out)
        self.assertEqual(d, 1, '路径C：明确应允 + 堕落≥20 + 欲望≥20 → 欢愉依恋 +1')
        self.assertIn(SU, out)

    def test_02_path_c_needs_dep_and_des(self):
        d = self._aff(panel={'好感': 16, '羞耻': 85, '堕落': 19, '欲望': 20},
                      shame_tag=ic._event_tag('SHAME_02'),
                      consent={'state': ic.CONSENT_YES, 'blocked_rank': 0})
        self.assertEqual(d, 0)
        d = self._aff(panel={'好感': 16, '羞耻': 85, '堕落': 20, '欲望': 19},
                      shame_tag=ic._event_tag('SHAME_02'),
                      consent={'state': ic.CONSENT_ACTIVE, 'blocked_rank': 0})
        self.assertEqual(d, 0)

    def test_03_path_d_neutral_at_higher_thresholds(self):
        out = set()
        d = self._aff(panel={'好感': 16, '羞耻': 85, '堕落': 30, '欲望': 30},
                      shame_tag=ic._event_tag('SHAME_02'),
                      consent={'state': ic.CONSENT_AMBIGUOUS, 'blocked_rank': 0}, consensual_out=out)
        self.assertEqual(d, 0, '路径D：不扣好感也不给正向')
        self.assertIn(SU, out)
        d = self._aff(panel={'好感': 16, '羞耻': 85, '堕落': 29, '欲望': 30},
                      shame_tag=ic._event_tag('SHAME_02'),
                      consent={'state': ic.CONSENT_AMBIGUOUS, 'blocked_rank': 0})
        self.assertEqual(d, 0)


class TurnTagCapTests(unittest.TestCase):
    def test_01_cap_six_keeps_fact_grade_first(self):
        a = [ic._event_tag('SHAME_02'), ic._event_tag('DS_01'), ic._event_tag('DEPRAVITY_02')]
        b = [ic._event_tag('AFFECTION_03'), ic._event_tag('DS_02'), ic._event_tag('DS_03'), ic._event_tag('DEPRAVITY_03')]
        grouped = {'shame_events': {SU: [a[0]]}, 'affection_events': {SU: [b[0]]},
                   'depravity_events': {SU: [a[2], b[3]]}, 'ds_events': {SU: [a[1], b[1], b[2]]}}
        grades = {('shame_events', SU, a[0]): 'A', ('ds_events', SU, a[1]): 'A',
                  ('depravity_events', SU, a[2]): 'A', ('affection_events', SU, b[0]): 'B',
                  ('ds_events', SU, b[1]): 'B', ('ds_events', SU, b[2]): 'B',
                  ('depravity_events', SU, b[3]): 'B'}
        notes = []
        sp._cap_turn_tags(ic, grouped, grades, notes, limit=6)
        kept = sum(len(grouped[g].get(SU, [])) for g in ('shame_events', 'affection_events', 'depravity_events', 'ds_events'))
        self.assertEqual(kept, 6)
        self.assertIn(a[0], grouped['shame_events'][SU])
        self.assertIn(a[1], grouped['ds_events'][SU])
        self.assertIn(a[2], grouped['depravity_events'][SU])
        self.assertTrue(any('每女主每回合至多 6' in n['text'] for n in notes))

    def test_02_under_six_untouched(self):
        grouped = {'shame_events': {SU: [ic._event_tag('SHAME_01')]}, 'affection_events': {},
                   'depravity_events': {}, 'ds_events': {SU: [ic._event_tag('DS_01')]}}
        notes = []
        sp._cap_turn_tags(ic, grouped, {}, notes, limit=6)
        self.assertEqual(grouped['shame_events'][SU], [ic._event_tag('SHAME_01')])
        self.assertEqual(notes, [])


class PositiveDerivationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='tmp_positive-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'txt文件').symlink_to(ROOT / 'txt文件', target_is_directory=True)
        (self.root / 'injection_core.py').symlink_to(ROOT / 'injection_core.py')
        self.engine = rr._engine(self.root, self.root)
        self.grouped = {g: {} for g in self.engine._load_event_registry()['groups']}

    def _state(self, **slot):
        st = save_store.default_state()
        st['npc_mind'][SU].update(slot)
        return st

    def test_01_recover_left_derives_affection_07(self):
        st = self._state(recover_left=1)
        facts = [dict(kind='care', heroine=SU, initiator='徐志北', occurred=True, result='accepted',
                      message_index=1, offset=0, evidence='她接过温水')]
        notes = []
        sp._derive_positive_events(self.engine, self.grouped, facts, st, 12, notes)
        self.assertIn(ic._event_tag('AFFECTION_07'), self.grouped['affection_events'][SU])

    def test_02_no_recover_left_no_07(self):
        st = self._state(recover_left=0)
        facts = [dict(kind='care', heroine=SU, initiator='徐志北', occurred=True, result='accepted',
                      message_index=1, offset=0, evidence='她接过温水')]
        sp._derive_positive_events(self.engine, self.grouped, facts, st, 12, [])
        self.assertEqual(self.grouped.get('affection_events', {}).get(SU, []), [])

    def test_03_c_touch_blocks_recovery_window(self):
        st = self._state(recover_left=2)
        facts = [dict(kind='care', heroine=SU, initiator='徐志北', occurred=True, result='accepted',
                      message_index=1, offset=0, evidence='她接过温水')]
        self.grouped['shame_events'][SU] = [ic._event_tag('SHAME_01')]
        sp._derive_positive_events(self.engine, self.grouped, facts, st, 12, [])
        self.assertEqual(self.grouped.get('affection_events', {}).get(SU, []), [])

    def test_04_repair_clears_contact_derives_affection_13(self):
        st = self._state(relations={'pending': {'接触': 11}})
        facts = [dict(kind='repair', heroine=SU, initiator=SU, occurred=True, result='confirmed', topic='接触',
                      message_index=2, offset=0, evidence='她愿意重新牵手')]
        sp._derive_positive_events(self.engine, self.grouped, facts, st, 12, [])
        self.assertEqual(self.grouped['affection_events'][SU], [ic._event_tag('AFFECTION_13')])

    def test_05_affection_13_cooldown_and_touch_guard(self):
        aff13 = ic._event_tag('AFFECTION_13')
        st = self._state(relations={'pending': {'接触': 11}},
                         aff_hist=[{'round': 11, 'delta': 3, 'tags': [aff13]}])
        facts = [dict(kind='repair', heroine=SU, initiator=SU, occurred=True, result='confirmed', topic='接触',
                      message_index=2, offset=0, evidence='她愿意重新牵手')]
        sp._derive_positive_events(self.engine, self.grouped, facts, st, 12, [])
        self.assertEqual(self.grouped.get('affection_events', {}).get(SU, []), [])

        st2 = self._state(relations={'pending': {'接触': 11}})
        facts2 = facts + [dict(kind='touch', heroine=SU, initiator='徐志北', occurred=True, result='confirmed',
                               rank=1, message_index=3, offset=0, evidence='他牵起她的手')]
        sp._derive_positive_events(self.engine, self.grouped, facts2, st2, 12, [])
        self.assertEqual(self.grouped.get('affection_events', {}).get(SU, []), [])


class NpcMindHistoryTests(unittest.TestCase):
    def _state(self, policy='v2'):
        st = save_store.default_state()
        st['mechanics']['settlement_policy'] = policy
        return st

    def test_01_hist_and_recover_left_recorded(self):
        st = self._state()
        sp.advance_npc_mind(st, active_cast=[SU], action_category='C', engine=ic,
                            aff_deltas={SU: -5}, source_round=7,
                            events={'affection_events': {SU: [ic._event_tag('AFFECTION_01')]},
                                    'shame_events': {}, 'ds_events': {}})
        slot = st['npc_mind'][SU]
        self.assertEqual(slot['recover_left'], 2)
        self.assertEqual(slot['aff_hist'][-1]['round'], 7)
        self.assertEqual(slot['aff_hist'][-1]['delta'], -5)

    def test_02_recover_left_decrements_on_affection_07(self):
        st = self._state()
        st['npc_mind'][SU]['recover_left'] = 2
        sp.advance_npc_mind(st, active_cast=[SU], action_category='A', engine=ic,
                            aff_deltas={SU: 2}, source_round=8,
                            events={'affection_events': {SU: [ic._event_tag('AFFECTION_07')]},
                                    'shame_events': {}, 'ds_events': {}})
        self.assertEqual(st['npc_mind'][SU]['recover_left'], 1)

    def test_03_repair_clears_pending_and_heals_more(self):
        st = self._state()
        st['npc_mind'][SU]['relations'] = {'pending': {'接触': 6}}
        st['npc_mind'][SU]['resentment'] = 40
        facts = [dict(kind='repair', heroine=SU, initiator=SU, occurred=True, result='confirmed', topic='接触',
                      message_index=1, offset=0, evidence='她愿意重新牵手')]
        sp.advance_npc_mind(st, active_cast=[SU], action_category='A', engine=ic, facts=facts,
                            aff_deltas={SU: 0}, source_round=9,
                            events={'affection_events': {}, 'shame_events': {}, 'ds_events': {}})
        self.assertNotIn('接触', (st['npc_mind'][SU].get('relations') or {}).get('pending') or {})
        self.assertEqual(st['npc_mind'][SU]['resentment'], 28)

    def test_04_legacy_v1_save_auto_upgrades_to_v2_and_tracks_hist(self):
        st = self._state(policy='v1')
        st = save_store.normalize_state(st)
        self.assertEqual(st['mechanics']['settlement_policy'], 'v2')
        sp.advance_npc_mind(st, active_cast=[SU], action_category='C', engine=ic,
                            aff_deltas={SU: -5}, source_round=7,
                            events={'affection_events': {SU: [ic._event_tag('AFFECTION_01')]},
                                    'shame_events': {}, 'ds_events': {}})
        self.assertEqual(st['npc_mind'][SU]['recover_left'], 2)
        self.assertEqual(st['npc_mind'][SU]['aff_hist'][-1]['delta'], -5)


class RenameAndSchemaTests(unittest.TestCase):
    def test_01_affection_02_tag_renamed_id_kept(self):
        self.assertEqual(ic._event_tag('AFFECTION_02'), '强逼胁迫')
        reg = rr._event_registry(ROOT, ic)
        self.assertIn('强逼胁迫', reg['affection_events'])
        self.assertNotIn('暴力下流_雪崩', reg['affection_events'])

    def test_02_affection_13_not_in_model_whitelist(self):
        import story_compiler as sc
        catalog = sc.compile_event_catalog(ROOT, live_mode=True)
        self.assertNotIn('尊重边界_修复', catalog['affection_events'])
        guide = (ROOT / 'txt文件/一键注入指南.txt').read_text(encoding='utf-8')
        self.assertNotIn('尊重边界_修复', guide)

    def test_04_consent_yes_tag_in_whitelist(self):
        import story_compiler as sc
        catalog = sc.compile_event_catalog(ROOT, live_mode=True)
        self.assertIn('明确应允', catalog['affection_events'])
        guide = (ROOT / 'txt文件/一键注入指南.txt').read_text(encoding='utf-8')
        self.assertIn('明确应允', guide)

    def test_03_old_save_gets_zero_defaults(self):
        old = copy.deepcopy(save_store.default_state())
        for h in save_store.HEROINES:
            old['npc_mind'][h].pop('aff_hist', None)
            old['npc_mind'][h].pop('recover_left', None)
        st = save_store.normalize_state(old)
        for h in save_store.HEROINES:
            self.assertEqual(st['npc_mind'][h]['aff_hist'], [])
            self.assertEqual(st['npc_mind'][h]['recover_left'], 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
