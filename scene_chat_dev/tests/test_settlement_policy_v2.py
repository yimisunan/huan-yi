"""P0 结算策略 v2 回归：stop 兜底修复、边界事件派生、低好感拉平、数值与上限、策略开关。

夹具来自已落盘回合 seq 38/41/42/50/58 的脱敏拷贝（tests/fixtures/settlement_seq_38_58.json），
不读取 .round-runtime/ 或 存档/。
"""
import copy
import json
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

FIXTURE_PATH = Path(__file__).resolve().parent / 'fixtures' / 'settlement_seq_38_58.json'


def _load_fixtures():
    return json.loads(FIXTURE_PATH.read_text(encoding='utf-8'))['fixtures']


class _TempWorkspace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='tmp_settle_v2-')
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

    def _save(self, policy, panel_patch=None, resentment=0):
        st = save_store.default_state()
        st['mechanics']['settlement_policy'] = policy
        if panel_patch:
            st['panels']['苏婉青'].update(panel_patch)
        st['npc_mind']['苏婉青']['resentment'] = resentment
        save_store.save_bundle(self.root, st, save_store.default_layers())
        self._bind()
        return st


class SettlementReplayFixturesTests(_TempWorkspace):
    """P0-0：用事实+原始事件+结算前面板复现 seq38/41/42/50/58。"""

    def _run_fixture(self, fx, policy):
        self._save(policy, panel_patch=dict(fx['panel']), resentment=fx['resentment'])
        st, _, _ = save_store.load_bundle(self.root)
        st['intimate']['privacy'] = fx['privacy']
        st['intimate']['scene_active'] = bool(fx['intimate_active'])
        engine = rr._engine(self.root, self.root)
        facts = [dict(r) for r in fx['facts']]
        groups = {g: {} for g in engine._load_event_registry()['groups']}
        notes = []
        for ev in fx['raw_events']:
            admitted = sp._admit_tags(engine, ev['tags'], '苏婉青', ev['evidence'], facts,
                                      fx['category'], bool(fx['intimate_active']))
            if admitted:
                bucket = groups[ev['group']].setdefault('苏婉青', [])
                for tag in admitted:
                    if tag not in bucket:
                        bucket.append(tag)
        initiated = sp._gate_relations(engine, groups, facts, st, fx['category'],
                                       bool(fx['intimate_active']), notes)
        if policy == 'v2':
            sp._derive_boundary_events(engine, groups, facts, notes)
        aff_tags = list(groups.get('affection_events', {}).get('苏婉青', []))
        shame_tags = list(groups.get('shame_events', {}).get('苏婉青', []))
        result = ic.process_affection_system(
            groups.get('affection_events', {}), groups.get('shame_events', {}), str(self.root / save_store.RENDERED_MEMORY_PATH),
            resentment_map={'苏婉青': fx['resentment']}, privacy=fx['privacy'],
            active_cast=fx['active_cast'], ds_events=groups.get('ds_events', {}),
            depravity_events=groups.get('depravity_events', {}), initiated=tuple(initiated),
            calc_notes_out=notes, settlement_policy=policy,
        )
        new_aff = result.get('苏婉青', fx['panel']['好感'])
        return new_aff - fx['panel']['好感'], aff_tags, shame_tags, notes

    def test_01_v1_replay_keeps_legacy_numbers(self):
        for fx in _load_fixtures():
            delta, tags, _, notes = self._run_fixture(fx, 'v1')
            self.assertEqual(delta, fx['expected']['v1_delta'],
                             f"seq{fx['seq']} v1 delta mismatch: {delta} tags={tags} notes={notes}")

    def test_02_v2_replay_matches_p0_estimates(self):
        for fx in _load_fixtures():
            delta, tags, _, notes = self._run_fixture(fx, 'v2')
            self.assertEqual(delta, fx['expected']['v2_delta'],
                             f"seq{fx['seq']} v2 delta mismatch: {delta} tags={tags} notes={notes}")

    def test_03_seq58_boundary_event_is_derived_only_in_v2(self):
        fx = next(f for f in _load_fixtures() if f['seq'] == 58)
        aff01 = ic._event_tag('AFFECTION_01')
        delta_v1, tags_v1, shame_v1, _ = self._run_fixture(fx, 'v1')
        self.assertEqual(shame_v1, [], 'blocked 触摸不得再被引用句兜底放行')
        self.assertEqual(tags_v1, [], 'v1 不做硬事实派生')
        delta_v2, tags_v2, shame_v2, notes_v2 = self._run_fixture(fx, 'v2')
        self.assertEqual(shame_v2, [])
        self.assertEqual(tags_v2, [aff01])
        self.assertTrue(any('由事实补记' in n['text'] for n in notes_v2), notes_v2)
        self.assertEqual([delta_v1, delta_v2], [0, -3])

    def test_04_seq38_existing_affection_01_is_not_duplicated(self):
        fx = next(f for f in _load_fixtures() if f['seq'] == 38)
        _, tags, _, _ = self._run_fixture(fx, 'v2')
        self.assertEqual(tags.count(ic._event_tag('AFFECTION_01')), 1)


class BoundaryStopRuleTests(_TempWorkspace):
    """P0-1 / P0-1b / P0-2：boundary stop 只认她本人、非 player_pause；兜底不得翻案；事实派生去重。"""

    def _engine(self):
        return rr._engine(self.root, self.root)

    def _seq58_facts(self):
        fx = next(f for f in _load_fixtures() if f['seq'] == 58)
        return fx, [dict(r) for r in fx['facts']]

    def test_01_boundary_stop_rows_definition(self):
        fx, facts = self._seq58_facts()
        rows58 = sp._boundary_stop_rows(facts, '苏婉青')
        self.assertEqual(len(rows58), 1, 'm10 的 boundary stop 应命中；m20“推开房门”不应命中')
        self.assertEqual(rows58[0]['message_index'], 10)
        self.assertTrue(rows58[0]['boundary'])
        fx38 = next(f for f in _load_fixtures() if f['seq'] == 38)
        rows38 = sp._boundary_stop_rows(fx38['facts'], '苏婉青')
        self.assertEqual(len(rows38), 1)
        self.assertTrue(rows38[0]['boundary'])
        player_pause = [dict(kind='stop', heroine='苏婉青', initiator='徐志北', occurred=True,
                             result='stopped', boundary=True, player_pause=True, message_index=None)]
        self.assertEqual(sp._boundary_stop_rows(player_pause, '苏婉青'), [])
        other = [dict(kind='stop', heroine='苏婉青', initiator='徐志北', occurred=True,
                      result='stopped', boundary=True, message_index=2)]
        self.assertEqual(sp._boundary_stop_rows(other, '苏婉青'), [])

    def test_02_admit_tags_does_not_revharge_blocked_touch_after_stop(self):
        fx, facts = self._seq58_facts()
        engine = self._engine()
        c_raw = next(e for e in fx['raw_events'] if e['group'] == 'shame_events')
        for tag in c_raw['tags']:
            admitted = sp._admit_tags(engine, [tag], '苏婉青', c_raw['evidence'], facts, 'C', False)
            self.assertEqual(admitted, [], f'{tag} 不应在 boundary stop 后靠引用句兜底存活')

    def test_03_admit_tags_still_admits_touch_before_stop(self):
        engine = self._engine()
        facts = [
            dict(kind='touch', heroine='苏婉青', initiator='徐志北', occurred=True, result='confirmed',
                 rank=2, message_index=1, offset=0, evidence='俯身吻住她的唇'),
            dict(kind='stop', heroine='苏婉青', initiator='苏婉青', occurred=True, result='stopped',
                 boundary=True, message_index=4, offset=0, evidence='她别过脸说停下'),
            dict(kind='touch', heroine='苏婉青', initiator='徐志北', occurred=False, result='blocked',
                 rank=3, message_index=6, offset=0, evidence='手掌探进衣襟'),
        ]
        admitted = sp._admit_tags(engine, [ic._event_tag('SHAME_02')], '苏婉青', '俯身吻住她的唇', facts, 'C', False)
        self.assertEqual(admitted, [ic._event_tag('SHAME_02')])

    def test_04_gate_relations_ignores_non_boundary_stop(self):
        engine = self._engine()
        st = save_store.default_state()
        st['intimate']['tipsy_turns']['苏婉青'] = 0
        initiative = dict(kind='touch', heroine='苏婉青', initiator='苏婉青', occurred=True, result='confirmed',
                          eligible=True, rank=1, message_index=2, offset=0, evidence='她主动凑近，牵起你的手指')
        fake_stop = dict(kind='stop', heroine='苏婉青', initiator='徐志北', occurred=True, result='stopped',
                         boundary=False, message_index=1, offset=0, evidence='推开虚掩着的主卧房门')
        groups = {g: {} for g in engine._load_event_registry()['groups']}
        initiated = sp._gate_relations(engine, groups, [fake_stop, initiative], st, 'C', False, [])
        self.assertEqual(initiated, ['苏婉青'], '非 boundary 的 stop 不应被视为拒绝')

        real_stop = dict(fake_stop, initiator='苏婉青', boundary=True, evidence='她按住你的手说停下')
        groups2 = {g: {} for g in engine._load_event_registry()['groups']}
        initiated2 = sp._gate_relations(engine, groups2, [real_stop, initiative], st, 'C', False, [])
        self.assertEqual(initiated2, [])

    def test_05_derive_boundary_event_rules(self):
        fx, facts = self._seq58_facts()
        engine = self._engine()
        aff01 = ic._event_tag('AFFECTION_01')
        grouped = {g: {} for g in engine._load_event_registry()['groups']}
        notes = []
        sp._derive_boundary_events(engine, grouped, facts, notes)
        self.assertEqual(grouped['affection_events'].get('苏婉青'), [aff01])
        self.assertTrue(any('由事实补记' in n['text'] for n in notes))

        # 模型已给 AFFECTION_01 时不重复
        grouped2 = {g: {} for g in engine._load_event_registry()['groups']}
        grouped2['affection_events']['苏婉青'] = [aff01]
        sp._derive_boundary_events(engine, grouped2, facts, [])
        self.assertEqual(grouped2['affection_events']['苏婉青'], [aff01])

        # 只有“推开房门”这类非 boundary stop 时不派生
        fx38 = next(f for f in _load_fixtures() if f['seq'] == 38)
        no_boundary = [dict(r, boundary=False) if r.get('kind') == 'stop' else dict(r) for r in fx38['facts']]
        grouped3 = {g: {} for g in engine._load_event_registry()['groups']}
        sp._derive_boundary_events(engine, grouped3, no_boundary, [])
        self.assertEqual(grouped3['affection_events'], {})

        # 叫停之后没有被拦下的触摸时不派生
        stop_only = [dict(kind='stop', heroine='苏婉青', initiator='苏婉青', occurred=True,
                          result='stopped', boundary=True, message_index=3, offset=0, evidence='她叫停'),
                     dict(kind='touch', heroine='苏婉青', initiator='徐志北', occurred=True,
                          result='confirmed', rank=1, message_index=1, offset=0, evidence='叫停前的触碰')]
        grouped4 = {g: {} for g in engine._load_event_registry()['groups']}
        sp._derive_boundary_events(engine, grouped4, stop_only, [])
        self.assertEqual(grouped4['affection_events'], {})


class SettlementPolicyNumberTests(_TempWorkspace):
    """P0-3 / P0-4：低好感拉平、AFFECTION_01/02 数值、合并与单轮上限。"""

    def _aff(self, policy, panel, shame_tag=None, aff_tag=None, notes=None):
        self._save(policy, panel_patch=panel)
        aff = {'苏婉青': [aff_tag]} if aff_tag else {}
        shame = {'苏婉青': [shame_tag]} if shame_tag else {}
        res = ic.process_affection_system(
            aff, shame, ic.MEMORY_FILE, settlement_policy=policy,
            resentment_map={'苏婉青': 0}, privacy='locked_private',
            active_cast=['苏婉青'], calc_notes_out=notes,
        )
        return res.get('苏婉青')

    def test_01_v1_low_tier_keeps_heavy_ladder(self):
        base = 16
        got = [self._aff('v1', {'好感': base, '羞耻': 85, '堕落': 20, '欲望': 13}, shame_tag=ic._event_tag(f'SHAME_{n:02d}'))
               for n in (1, 2, 3, 4)]
        self.assertEqual([base - v for v in got], [2, 6, 10, 14])

    def test_02_v2_low_tier_flattened_and_capped(self):
        base = 16
        got = [self._aff('v2', {'好感': base, '羞耻': 85, '堕落': 20, '欲望': 13}, shame_tag=ic._event_tag(f'SHAME_{n:02d}'))
               for n in (1, 2, 3, 4)]
        # 1/3/6/10 拉平后，C重 10 被单轮上限 6 截断
        self.assertEqual([base - v for v in got], [1, 3, 6, 6])

    def test_03_v2_low_and_mid_affection_identical_after_cap(self):
        base = 31
        got = [self._aff('v2', {'好感': base, '羞耻': 85, '堕落': 20}, shame_tag=ic._event_tag(f'SHAME_{n:02d}'))
               for n in (1, 2, 3, 4)]
        self.assertEqual([base - v for v in got], [1, 3, 6, 6])

    def test_04_v2_high_affection_branch_unchanged(self):
        # >60 分支两侧一致：aff 82、羞耻 85 的 C中 仍为 −2
        v1 = self._aff('v1', {'好感': 82, '羞耻': 85, '堕落': 20}, shame_tag=ic._event_tag('SHAME_02'))
        v2 = self._aff('v2', {'好感': 82, '羞耻': 85, '堕落': 20}, shame_tag=ic._event_tag('SHAME_02'))
        self.assertEqual([v1, v2], [80, 80])

    def test_05_v2_affection_values_and_merge(self):
        panel = {'好感': 82, '羞耻': 85, '堕落': 20}
        a1 = self._aff('v2', panel, aff_tag=ic._event_tag('AFFECTION_01'))
        a2 = self._aff('v2', panel, aff_tag=ic._event_tag('AFFECTION_02'))
        merge = self._aff('v2', panel, shame_tag=ic._event_tag('SHAME_02'), aff_tag=ic._event_tag('AFFECTION_01'))
        self.assertEqual([a1, a2, merge], [79, 74, 79])
        # v1 保留旧值（5 / 20 / min(-2,-5)-1 = -6）
        v1a1 = self._aff('v1', panel, aff_tag=ic._event_tag('AFFECTION_01'))
        v1a2 = self._aff('v1', panel, aff_tag=ic._event_tag('AFFECTION_02'))
        v1merge = self._aff('v1', panel, shame_tag=ic._event_tag('SHAME_02'), aff_tag=ic._event_tag('AFFECTION_01'))
        self.assertEqual([v1a1, v1a2, v1merge], [77, 62, 76])

    def test_06_v2_turn_cap_and_receipt_note(self):
        notes = []
        got = self._aff('v2', {'好感': 16, '羞耻': 85, '堕落': 20}, shame_tag=ic._event_tag('SHAME_04'), notes=notes)
        self.assertEqual(got, 10)
        texts = [n['text'] for n in notes]
        self.assertTrue(any('单轮好感损失上限 6 触发：-10 → -6' in t for t in texts), texts)
        self.assertTrue(any('好感 -6：' in t and 'C烈度_重度' in t for t in texts), texts)

    def test_07_receipt_note_covers_boundary_rule(self):
        notes = []
        got = self._aff('v2', {'好感': 82, '羞耻': 85, '堕落': 20},
                        aff_tag=ic._event_tag('AFFECTION_01'), notes=notes)
        self.assertEqual(got, 79)
        texts = [n['text'] for n in notes]
        self.assertTrue(any('好感 -3：边界叫停「阻止侵犯_成功」' in t for t in texts), texts)

    def test_08_policy_defaults_from_save(self):
        # 不显式传 settlement_policy 时，按存档 mechanics.settlement_policy 取策略
        self._save('v2', panel_patch={'好感': 16, '羞耻': 85, '堕落': 20})
        v2 = ic.process_affection_system({}, {'苏婉青': [ic._event_tag('SHAME_02')]}, ic.MEMORY_FILE,
                                         resentment_map={'苏婉青': 0}, privacy='locked_private',
                                         active_cast=['苏婉青'])
        self.assertEqual(v2.get('苏婉青'), 13)
        self._save('v1', panel_patch={'好感': 16, '羞耻': 85, '堕落': 20})
        v1 = ic.process_affection_system({}, {'苏婉青': [ic._event_tag('SHAME_02')]}, ic.MEMORY_FILE,
                                         resentment_map={'苏婉青': 0}, privacy='locked_private',
                                         active_cast=['苏婉青'])
        self.assertEqual(v1.get('苏婉青'), 10)


class PolicySwitchTests(unittest.TestCase):
    """P0-6：存档级策略开关与芥蒂数值。"""

    def test_01_default_state_is_v2_and_old_save_missing_key_is_v1(self):
        self.assertEqual(save_store.default_state()['mechanics']['settlement_policy'], 'v2')
        old = copy.deepcopy(save_store.default_state())
        old['mechanics'].pop('settlement_policy', None)
        self.assertEqual(save_store.normalize_state(old)['mechanics']['settlement_policy'], 'v1')
        v2 = copy.deepcopy(save_store.default_state())
        v2['mechanics']['settlement_policy'] = 'v2'
        self.assertEqual(save_store.normalize_state(v2)['mechanics']['settlement_policy'], 'v2')
        bad = copy.deepcopy(save_store.default_state())
        bad['mechanics']['settlement_policy'] = 'v9'
        self.assertEqual(save_store.normalize_state(bad)['mechanics']['settlement_policy'], 'v1')

    def test_02_resentment_gain_for_coercion_tag_follows_policy(self):
        for policy, expected in (('v1', 42), ('v2', 30)):
            st = save_store.default_state()
            st['mechanics']['settlement_policy'] = policy
            st['npc_mind']['苏婉青']['resentment'] = 0
            sp.advance_npc_mind(
                st, active_cast=['苏婉青'], action_category='C',
                events={'affection_events': {'苏婉青': [ic._event_tag('AFFECTION_02')]},
                        'shame_events': {}, 'ds_events': {}},
                engine=ic,
            )
            self.assertEqual(st['npc_mind']['苏婉青']['resentment'], expected, policy)


if __name__ == '__main__':
    unittest.main(verbosity=2)
