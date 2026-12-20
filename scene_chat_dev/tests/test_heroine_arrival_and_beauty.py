"""Tests for scheduled heroine arrivals (waiting in place), ETA channel, and 徐念薇 face-drought nudges."""
import copy
import json
import pathlib
import shutil
import sys
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(pathlib.Path(__file__).parent))

import interaction_runtime as ir
import round_runtime as rr
import save_store
import story_compiler as sc
import story_progression as sp
import story_service as ss
from _workspace_helpers import complete_current_playback, make_isolated_workspace


def _clock(time_str, day=1):
    return {'day': day, 'time': time_str}


class HeroineArrivalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = make_isolated_workspace()
        self.mem_path = self.tmp / rr.FILES[0]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---------- helpers ----------
    def _write_presence(self, presence, clock=None):
        st = save_store.default_state()
        st['presence'] = {k: dict(v) for k, v in presence.items()}
        ms = save_store.default_memory_store(prologue_active=False)
        save_store.save_bundle(self.tmp, st, ms)
        return st

    def _reconcile(self, clock, weekday, player_loc, presence, **kwargs):
        self._write_presence(presence)
        import injection_core as ic
        old_base, old_mem = ic.BASE_DIR, ic.MEMORY_FILE
        try:
            ic.BASE_DIR = str(self.tmp)
            ic.MEMORY_FILE = str(self.mem_path)
            moves = sp.reconcile_offstage_presence(
                ic, self.mem_path, clock, weekday, player_loc, **kwargs
            )
            after = ic.parse_presence_from_memory(self.mem_path.read_text(encoding='utf-8'))
        finally:
            ic.BASE_DIR, ic.MEMORY_FILE = old_base, old_mem
        return moves, after

    def _base_presence(self, player='徐家主宅'):
        return {
            '徐志北': {'location': player, 'reason': '停留'},
            '沈知韫': {'location': '公司', 'reason': '工作日上班中'},
            '徐念薇': {'location': '大学', 'reason': '工作日在大学'},
            '苏婉青': {'location': '市中心顶层公寓', 'reason': '常住'},
        }

    def test_01_schedule_pure_function_boundaries(self):
        # 沈知韫 leaves office at 16:00 on a workday and goes home
        self.assertEqual(sp.schedule_target('沈知韫', '周一', 16 * 60, {'location': '公司', 'reason': '工作日上班中'}), ('徐家主宅', '常住'))
        self.assertEqual(sp.schedule_target('沈知韫', '周一', 9 * 60, {'location': '徐家主宅', 'reason': '常住'}), ('公司', '工作日上班中'))
        # overtime reason keeps her in the office until the day rolls over
        self.assertIsNone(sp.schedule_target('沈知韫', '周一', 20 * 60, {'location': '公司', 'reason': '临时加班复核账目'}))
        self.assertEqual(
            sp.schedule_target('沈知韫', '周一', 20 * 60, {'location': '公司', 'reason': '临时加班复核账目'}, overnight=True),
            ('徐家主宅', '常住'),
        )
        # 徐念薇: university until 17:00, studio until 22:00, then home
        self.assertEqual(sp.schedule_target('徐念薇', '周三', 16 * 60 + 59, {'location': '大学'})[0], '大学')
        self.assertEqual(sp.schedule_target('徐念薇', '周三', 18 * 60, {'location': '大学'})[0], '工作室')
        self.assertEqual(sp.schedule_target('徐念薇', '周三', 22 * 60 + 10, {'location': '工作室'})[0], '徐家主宅')
        # 苏婉青 visits Tue/Fri afternoon and Sunday late morning only
        self.assertIsNone(sp.schedule_target('苏婉青', '周三', 16 * 60, {'location': '市中心顶层公寓'}))
        self.assertEqual(sp.schedule_target('苏婉青', '周五', 16 * 60, {'location': '市中心顶层公寓'})[0], '徐家主宅')
        self.assertEqual(sp.schedule_target('苏婉青', '周日', 10 * 60, {'location': '市中心顶层公寓'})[0], '徐家主宅')
        # already co-located actors never get a schedule target toward the player's room
        self.assertIsNone(sp.next_arrival_minutes('沈知韫', '周一', 15 * 60, {'location': '徐家主宅'}, '徐家主宅', limit=45))

    def test_02_next_arrival_minutes_window(self):
        info = {'location': '公司', 'reason': '工作日上班中'}
        self.assertEqual(sp.next_arrival_minutes('沈知韫', '周一', 15 * 60 + 40, info, '徐家主宅', limit=45), 20)
        self.assertIsNone(sp.next_arrival_minutes('沈知韫', '周一', 15 * 60 + 10, info, '徐家主宅', limit=45))

    def test_03_waiting_in_place_lets_scheduled_arrival_land(self):
        moves, after = self._reconcile(
            _clock('16:05'), '周一', '徐家主宅', self._base_presence(),
            overnight=False, day_crossed=False, player_moved=False,
        )
        shen = next((m for m in moves if m['name'] == '沈知韫'), None)
        self.assertIsNotNone(shen, moves)
        self.assertEqual(shen['kind'], 'arrival')
        self.assertEqual(shen['to'], '徐家主宅')
        self.assertEqual(after['沈知韫']['location'], '徐家主宅')

    def test_04_xu_nianwei_studio_hours_not_pulled_home_before_22(self):
        pres = self._base_presence()
        pres['徐念薇'] = {'location': '大学', 'reason': '工作日在大学'}
        moves, after = self._reconcile(
            _clock('18:00'), '周三', '徐家主宅', pres,
            overnight=False, day_crossed=False, player_moved=False,
        )
        self.assertEqual(after['徐念薇']['location'], '工作室')
        self.assertNotIn('arrival', [m.get('kind') for m in moves if m['name'] == '徐念薇'])
        moves2, after2 = self._reconcile(
            _clock('22:10'), '周三', '徐家主宅', self._base_presence(),
            overnight=False, day_crossed=False, player_moved=False,
        )
        nw = next((m for m in moves2 if m['name'] == '徐念薇' and m.get('kind') == 'arrival'), None)
        self.assertIsNotNone(nw, moves2)
        self.assertEqual(nw['kind'], 'arrival')
        self.assertEqual(after2['徐念薇']['location'], '徐家主宅')

    def test_05_su_wanqing_visit_window(self):
        moves, after = self._reconcile(
            _clock('16:00'), '周三', '徐家主宅', self._base_presence(),
            overnight=False, day_crossed=False, player_moved=False,
        )
        self.assertNotIn('苏婉青', [m['name'] for m in moves])
        self.assertEqual(after['苏婉青']['location'], '市中心顶层公寓')
        moves2, after2 = self._reconcile(
            _clock('16:00'), '周五', '徐家主宅', self._base_presence(),
            overnight=False, day_crossed=False, player_moved=False,
        )
        su = next((m for m in moves2 if m['name'] == '苏婉青'), None)
        self.assertIsNotNone(su, moves2)
        self.assertEqual(su['kind'], 'arrival')
        self.assertEqual(after2['苏婉青']['location'], '徐家主宅')

    def test_06_intimate_or_locked_private_defers_arrival(self):
        for gate in ({'scene_active': True, 'privacy': 'open_public'}, {'scene_active': False, 'privacy': 'locked_private'}):
            moves, after = self._reconcile(
                _clock('16:05'), '周一', '徐家主宅', self._base_presence(),
                overnight=False, day_crossed=False, player_moved=False,
                intimate=gate,
            )
            self.assertNotIn('沈知韫', [m['name'] for m in moves], gate)
            self.assertEqual(after['沈知韫']['location'], '公司')
        # Once the gate lifts, the same deterministic schedule lands her on the very next check.
        moves_ok, after_ok = self._reconcile(
            _clock('16:10'), '周一', '徐家主宅', self._base_presence(),
            overnight=False, day_crossed=False, player_moved=False,
            intimate={'scene_active': False, 'privacy': 'open_public'},
        )
        self.assertIn('沈知韫', [m['name'] for m in moves_ok])
        self.assertEqual(after_ok['沈知韫']['location'], '徐家主宅')

    def test_07_co_present_heroine_is_never_moved_away(self):
        pres = self._base_presence()
        pres['沈知韫'] = {'location': '徐家主宅', 'reason': '提前回家'}
        moves, after = self._reconcile(
            _clock('09:30'), '周一', '徐家主宅', pres,
            overnight=False, day_crossed=False, player_moved=False,
        )
        self.assertNotIn('沈知韫', [m['name'] for m in moves])
        self.assertEqual(after['沈知韫']['location'], '徐家主宅')

    def test_08_validate_scene_state_npc_arrivals(self):
        ss_ok = rr._validate_scene_state(
            {'npc_arrivals': {'徐念薇': {'eta_min': 25, 'reason': '赶赴家宴'}}},
            active_cast=['沈知韫'],
            building_cast=['沈知韫'],
        )
        self.assertEqual(ss_ok['npc_arrivals']['徐念薇']['eta_min'], 25)
        self.assertEqual(ss_ok['npc_arrivals']['徐念薇']['reason'], '赶赴家宴')

        # co-present and unregistered names are dropped
        ss_drop = rr._validate_scene_state(
            {'npc_arrivals': {'沈知韫': {'eta_min': 20}, '林秘书': {'eta_min': 15}, '徐念薇': 'soon'}},
            active_cast=['沈知韫'],
            building_cast=['沈知韫'],
        )
        self.assertEqual((ss_drop or {}).get('npc_arrivals'), None)

        # eta_min clamped into 5..120 and non-positive skipped
        ss_clamp = rr._validate_scene_state(
            {'npc_arrivals': {'徐念薇': {'eta_min': 300}, '苏婉青': {'eta_min': 0}, '徐承邺': {'eta_min': 2}}},
            active_cast=['沈知韫'],
            building_cast=['沈知韫'],
        )
        self.assertEqual(ss_clamp['npc_arrivals']['徐念薇']['eta_min'], 120)
        self.assertEqual(ss_clamp['npc_arrivals']['徐承邺']['eta_min'], 5)
        self.assertNotIn('苏婉青', ss_clamp['npc_arrivals'])

        with self.assertRaises(rr.RoundError):
            rr._validate_scene_state({'npc_arrivals': ['徐念薇']}, active_cast=['沈知韫'])

    def test_09_arrivals_state_roundtrip_and_legacy_save(self):
        legacy = save_store.normalize_state({'version': save_store.SAVE_SCHEMA_VERSION})
        self.assertEqual(legacy['arrivals'], {'pending': [], 'landed': []})

        raw = {
            'version': save_store.SAVE_SCHEMA_VERSION,
            'arrivals': {
                'pending': [
                    {'who': '徐念薇', 'dest': '徐家主宅', 'eta': {'day': 2, 'time': '18:55'},
                     'reason': '赶赴家宴', 'source': 'story', 'set_at': {'day': 2, 'time': '18:30'}},
                    {'who': '徐念薇', 'dest': '徐家主宅', 'eta': {'day': 2, 'time': '19:10'},
                     'reason': '改约晚点', 'source': 'story', 'set_at': {'day': 2, 'time': '18:40'}},
                    {'who': '路人甲', 'dest': '徐家主宅', 'eta': {'day': 2, 'time': '19:00'},
                     'set_at': {'day': 2, 'time': '18:30'}},
                    {'who': '苏婉青', 'dest': '月球', 'eta': {'day': 2, 'time': '19:00'},
                     'set_at': {'day': 2, 'time': '18:30'}},
                ],
                'landed': [
                    {'who': '沈知韫', 'from': '公司', 'dest': '徐家主宅', 'reason': '常住',
                     'source': 'schedule', 'action_index': 12},
                    {'who': '陌生人', 'from': '', 'dest': '徐家主宅', 'action_index': 3},
                ],
            },
        }
        norm = save_store.normalize_state(raw)['arrivals']
        self.assertEqual(len(norm['pending']), 1)
        self.assertEqual(norm['pending'][0]['reason'], '改约晚点')
        self.assertEqual(norm['pending'][0]['eta'], {'day': 2, 'time': '19:10'})
        self.assertEqual(len(norm['landed']), 1)
        self.assertEqual(norm['landed'][0]['action_index'], 12)
        self.assertEqual(norm['landed'][0]['source'], 'schedule')

    def test_10_eta_pending_lands_on_time_and_drops_when_player_leaves(self):
        arrivals = save_store.normalize_arrivals_state({'pending': [
            {'who': '徐念薇', 'dest': '徐家主宅', 'eta': {'day': 1, 'time': '18:55'},
             'reason': '赶赴家宴', 'source': 'story', 'set_at': {'day': 1, 'time': '18:30'}},
        ]})
        moves, after = self._reconcile(
            _clock('18:50'), '周三', '徐家主宅', self._base_presence(),
            overnight=False, day_crossed=False, player_moved=False, arrivals=arrivals, action_index=7,
        )
        self.assertNotIn('arrival', [m.get('kind') for m in moves if m['name'] == '徐念薇'])
        self.assertEqual(len(arrivals['pending']), 1)
        self.assertFalse(any(e['who'] == '徐念薇' for e in arrivals['landed']))

        moves2, after2 = self._reconcile(
            _clock('18:56'), '周三', '徐家主宅', self._base_presence(),
            overnight=False, day_crossed=False, player_moved=False, arrivals=arrivals, action_index=8,
        )
        nw = next((m for m in moves2 if m['name'] == '徐念薇' and m.get('kind') == 'arrival'), None)
        self.assertIsNotNone(nw, moves2)
        self.assertEqual(nw['kind'], 'arrival')
        self.assertEqual(after2['徐念薇']['location'], '徐家主宅')
        self.assertEqual(arrivals['pending'], [])
        landed = [e for e in arrivals['landed'] if e['who'] == '徐念薇']
        self.assertEqual(len(landed), 1)
        self.assertEqual(landed[0]['source'], 'story')
        self.assertEqual(landed[0]['action_index'], 8)
        self.assertEqual(landed[0]['dest'], '徐家主宅')

        # Player moved away before ETA: the pending entry is dropped, no cross-location chase
        arrivals_lost = save_store.normalize_arrivals_state({'pending': [
            {'who': '徐念薇', 'dest': '徐家主宅', 'eta': {'day': 1, 'time': '18:55'},
             'reason': '赶赴家宴', 'source': 'story', 'set_at': {'day': 1, 'time': '18:30'}},
        ]})
        moves3, after3 = self._reconcile(
            _clock('18:56'), '周三', '公司', self._base_presence(player='公司'),
            overnight=False, day_crossed=False, player_moved=True, arrivals=arrivals_lost, action_index=9,
        )
        self.assertEqual(arrivals_lost['pending'], [])
        self.assertFalse(any(m.get('kind') == 'arrival' for m in moves3))
        self.assertNotEqual(after3['徐念薇']['location'], '公司')

    def test_11_eta_deferred_while_scene_is_private(self):
        arrivals = save_store.normalize_arrivals_state({'pending': [
            {'who': '徐念薇', 'dest': '市中心顶层公寓', 'eta': {'day': 1, 'time': '21:00'},
             'reason': '送画上门', 'source': 'story', 'set_at': {'day': 1, 'time': '20:40'}},
        ]})
        moves, after = self._reconcile(
            _clock('21:05'), '周三', '市中心顶层公寓', self._base_presence(player='市中心顶层公寓'),
            overnight=False, day_crossed=False, player_moved=False,
            intimate={'scene_active': False, 'privacy': 'under_cover'}, arrivals=arrivals, action_index=4,
        )
        self.assertNotIn('arrival', [m.get('kind') for m in moves if m['name'] == '徐念薇'])
        self.assertEqual(len(arrivals['pending']), 1)
        self.assertEqual(arrivals['landed'], [])

    # ---------- compiler-side prompts ----------
    def _delta(self, *, cast, location, weekday='周三', clock_time='09:10', arrivals=None, action_index=0, history=(), text='站在原地等一会儿', intimate=None, include_full_anchor=False):
        mem = save_store.render_memory_txt(save_store.default_state(), save_store.default_layers())
        st = {
            'location': location, 'cast': list(cast), 'presence': {}, 'panels': [], 'items': [],
            'tasks': {'current': None, 'history': []},
        }
        if arrivals is not None:
            st['arrivals'] = arrivals
        if intimate is not None:
            st['intimate'] = intimate
        proj = {'text': '【L1】x', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        raw = sc.build_user_delta(
            REPO, st, proj, history=list(history), new_history_only=[], text=text,
            selected={'segment_id': 's1', 'option_id': 'A'}, resolved_op=None, intent_evidence=None,
            preview_cost={'before': 100, 'reserved': 5},
            runtime={'clock': _clock(clock_time), 'memory_round': 1, 'phase': 'ready', 'action_index': action_index},
            memory_text=mem, include_full_anchor=include_full_anchor, mode='dual_stream_v2', weekday=weekday,
        )
        return json.loads(raw)

    def test_12_arrival_now_only_on_landing_turn(self):
        arrivals = {
            'pending': [],
            'landed': [{
                'who': '徐念薇', 'from': '工作室', 'dest': '徐家主宅', 'reason': '赶赴家宴',
                'source': 'story', 'action_index': 21,
            }],
        }
        d_hit = self._delta(cast=['徐念薇'], location='徐家主宅', arrivals=arrivals, action_index=21)
        self.assertIn('arrival_now', d_hit)
        entry = d_hit['arrival_now']['entries'][0]
        self.assertEqual(entry['who'], '徐念薇')
        self.assertEqual(entry['from'], '工作室')
        self.assertEqual(entry['reason'], '赶赴家宴')
        self.assertIn('不替玩家做决定', d_hit['arrival_now']['rule'])
        self.assertNotIn('campus_reputation_hint', d_hit)

        d_next = self._delta(cast=['徐念薇'], location='徐家主宅', arrivals=arrivals, action_index=22)
        self.assertNotIn('arrival_now', d_next)

        # landing somewhere else / absent from cast yields nothing
        d_other = self._delta(cast=['沈知韫'], location='公司', arrivals=arrivals, action_index=21)
        self.assertNotIn('arrival_now', d_other)

    def test_13_campus_reputation_hint_on_university_landing(self):
        arrivals = {
            'pending': [],
            'landed': [{
                'who': '徐念薇', 'from': '工作室', 'dest': '大学', 'reason': '回校交画',
                'source': 'story', 'action_index': 5,
            }],
        }
        d = self._delta(cast=['徐念薇'], location='大学', arrivals=arrivals, action_index=5)
        self.assertIn('校花', d.get('campus_reputation_hint', ''))
        self.assertIn('不写成旁白夸赞', d.get('campus_reputation_hint', ''))
        d_home = self._delta(cast=['徐念薇'], location='徐家主宅', arrivals={**arrivals, 'landed': [{**arrivals['landed'][0], 'dest': '徐家主宅'}]}, action_index=5)
        self.assertNotIn('campus_reputation_hint', d_home)

    def test_14_arrival_outlook_only_within_window(self):
        # ETA 20 minutes out -> within the 120-minute outlook window
        arrivals = {'pending': [{
            'who': '苏婉青', 'dest': '徐家主宅', 'eta': {'day': 1, 'time': '09:30'},
            'reason': '回主宅请安看望', 'source': 'story', 'set_at': {'day': 1, 'time': '09:00'},
        }], 'landed': []}
        d = self._delta(cast=['沈知韫'], location='徐家主宅', clock_time='09:10', arrivals=arrivals)
        eta_entries = [e for e in d['arrival_outlook']['entries'] if e['kind'] == 'eta']
        self.assertEqual(eta_entries, [{'who': '苏婉青', 'in_min': 20, 'kind': 'eta'}])
        self.assertIn('到场前不得开口或有当场动作', d['arrival_outlook']['rule'])

        # far-future ETA is not advertised (and the player's own companions never outlook)
        far = {'pending': [{
            'who': '苏婉青', 'dest': '徐家主宅', 'eta': {'day': 1, 'time': '14:00'},
            'reason': '回主宅请安看望', 'source': 'story', 'set_at': {'day': 1, 'time': '09:00'},
        }], 'landed': []}
        d_far = self._delta(cast=['沈知韫'], location='徐家主宅', clock_time='09:10', arrivals=far)
        self.assertFalse(any(e['who'] == '苏婉青' for e in (d_far.get('arrival_outlook') or {}).get('entries', [])))

        # Schedule-derived outlook: 沈知韫 leaves the office at 16:00, so at 15:40 she is 20 minutes out.
        d_sched = self._delta(cast=[], location='徐家主宅', weekday='周一', clock_time='15:40')
        sched = [e for e in d_sched['arrival_outlook']['entries'] if e.get('kind') == 'schedule' and e['who'] == '沈知韫']
        self.assertEqual(sched, [{'who': '沈知韫', 'in_min': 20, 'kind': 'schedule'}])

        # No arrival pressure on an empty calendar midday Sunday for 沈知韫? still schedule may exist; just assert no eta entries
        d_quiet = self._delta(cast=['沈知韫'], location='徐家主宅', weekday='周一', clock_time='15:40')
        self.assertFalse(any(e['who'] == '沈知韫' for e in (d_quiet.get('arrival_outlook') or {}).get('entries', [])))

    def test_15_empty_arrivals_keeps_delta_compact(self):
        d = self._delta(cast=['沈知韫'], location='公司', clock_time='10:00')
        self.assertNotIn('arrival_now', d)
        self.assertNotIn('campus_reputation_hint', d)

    def test_15b_player_move_or_overnight_schedule_shift_is_not_an_arrival(self):
        for kw in ({'player_moved': True}, {'overnight': True}, {'day_crossed': True}):
            arrivals = {'pending': [], 'landed': []}
            args = {'overnight': False, 'day_crossed': False, 'player_moved': False}
            args.update(kw)
            moves, after = self._reconcile(
                _clock('16:05'), '周一', '徐家主宅', self._base_presence(),
                arrivals=arrivals, action_index=3, **args,
            )
            self.assertEqual(after['沈知韫']['location'], '徐家主宅', kw)
            self.assertEqual(arrivals['landed'], [], kw)
            self.assertNotIn('arrival', [m.get('kind') for m in moves], kw)

    def test_15c_offstage_arrival_channel_only_in_waiting_context(self):
        d = self._delta(cast=[], location='徐家主宅', weekday='周三', clock_time='17:10', text='家宴快开席了，我在厅里等她们到齐')
        self.assertIn('offstage_arrival_channel', d)
        self.assertIn('分钟', d['offstage_arrival_channel'])
        self.assertIn('arrival_now', d['offstage_arrival_channel'])
        d_plain = self._delta(cast=[], location='徐家主宅', weekday='周三', clock_time='17:10', text='翻看桌上的账本')
        self.assertNotIn('offstage_arrival_channel', d_plain)
        d_full = self._delta(cast=['沈知韫', '徐念薇', '苏婉青'], location='徐家主宅', text='家宴开席了')
        self.assertNotIn('offstage_arrival_channel', d_full)

    def test_15d_campus_reputation_hint_on_first_turn_at_university(self):
        d = self._delta(cast=['徐念薇'], location='大学', weekday='周三', clock_time='10:00', text='去画室找二姐')
        self.assertIn('校花', d.get('campus_reputation_hint', ''))

    # ---------- 徐念薇 face drought ----------
    def _hist(self, texts):
        return [{'messages': [{'kind': 'narration', 'text': t}]} for t in texts]

    def test_16_xu_nianwei_face_drought_triggers_only_when_absent_from_recent_prose(self):
        # Back-turned / non-reaction prose does NOT trigger forced face-drought nagging
        back_turned = sc.analyze_recent_prose_rhythm(
            self._hist(['徐念薇站在画架前，背对着没回头。'] * 3),
            current_cast=['徐念薇'], intimate_active=False,
        )
        self.assertNotIn('近几幕没写到徐念薇的脸', back_turned)
        self.assertNotIn('若眼前有具体诱因', back_turned)

        # Positive case 1: 2 turns of attributed protagonist attraction reaction without object sensory details -> gentle cue
        empty_react = sc.analyze_recent_prose_rhythm(
            self._hist([
                '徐念薇站在一旁，你心跳加速，雪白的纸压在桌边。',
                '她又朝你这边走近半步，你喉结一滚、心头一热。',
            ]),
            current_cast=['徐念薇'], intimate_active=False, visible_heroines=['徐念薇'],
        )
        self.assertIn('若眼前有具体诱因', empty_react)

        # Positive case 2: confirmed face-to-face fresh visual opportunity without face/body -> visual_focus_cue
        d_vis = self._delta(
            cast=['徐念薇'], location='工作室', weekday='周三', clock_time='18:00',
            text='我把刚买的冰苏打水递给徐念薇',
            intimate={**save_store.default_intimate(), 'present_actors': ['徐念薇'], 'room_confirmed': True},
            include_full_anchor=True,
            history=[{'sequence': 1, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '沈知韫合上文件。'}]}],
        )
        self.assertIn('借徐念薇眼下的动作带出可见的脸部特征', d_vis.get('visual_focus_cue', ''))

        # A face/sensory word attributed to Xu Nianwei resets the empty-reaction nudge
        quiet = sc.analyze_recent_prose_rhythm(
            self._hist([
                '徐念薇垂睫看着你，唇线紧抿，你心跳加速。',
                '她眼尾微垂、瓜子脸微侧，你喉结一滚。',
            ]),
            current_cast=['徐念薇'], intimate_active=False, visible_heroines=['徐念薇'],
        )
        self.assertNotIn('若眼前有具体诱因', quiet)

        # Other casts / uninvolved heroines are unaffected
        other = sc.analyze_recent_prose_rhythm(
            self._hist(['沈知韫站在窗边没回头。'] * 3),
            current_cast=['沈知韫'], intimate_active=False,
        )
        self.assertNotIn('若眼前有具体诱因', other)

        # Intimate scenes skip the daily empty-reaction nudge
        intimate = sc.analyze_recent_prose_rhythm(
            self._hist([
                '徐念薇站在一旁，你心跳加速。',
                '你喉结一滚、心头一热。',
            ]),
            current_cast=['徐念薇'], intimate_active=True, visible_heroines=['徐念薇'],
        )
        self.assertNotIn('若眼前有具体诱因', intimate)

        # Too few turns (1 turn) -> silent
        short = sc.analyze_recent_prose_rhythm(
            self._hist(['徐念薇站在一旁，你心跳加速。']),
            current_cast=['徐念薇'], intimate_active=False, visible_heroines=['徐念薇'],
        )
        self.assertNotIn('若眼前有具体诱因', short)

    def test_17_logline_alone_is_not_enough(self):
        hint = sc.analyze_recent_prose_rhythm(
            self._hist(['窗外的雨下了一整夜。'] * 3),
            current_cast=['徐念薇'], intimate_active=False,
        )
        self.assertNotIn('近几幕没写到徐念薇的脸', hint)

    # ---------- integration: settlement + next-turn director skip ----------
    def _begin_game(self, svc, time_str='15:30'):
        snap = svc.interaction_snapshot()
        sp.create(svc, {
            'request_id': 'xnw-begin',
            'base_revision': snap['revision'],
            'save_epoch': snap['save_epoch'],
            'action': '继续当前剧情',
            'entry_mode': ir.MODE,
            'operation': None,
            'selection': {'segment_id': '', 'option_id': 'BEGIN'},
            'model_key': None,
        })
        tasks = svc._read()
        job = tasks['jobs']['xnw-begin']
        job['status'] = 'validating'
        svc._write(tasks)
        payload = {
            'schema_version': 3,
            'entry_mode': ir.MODE,
            'request_id': 'xnw-begin',
            'base_revision': job['working_revision'],
            'input': '继续当前剧情',
            'messages': [{'kind': 'narration', 'speaker': '', 'text': '主宅客厅里安静下来，茶盏冒着微热白气。'}],
            'decision': {
                'prompt': '客厅里安静下来，你准备如何继续？',
                'options': [
                    {'id': 'A', 'text': '坐下慢慢等'},
                    {'id': 'B', 'text': '问问管家今天的安排'},
                    {'id': 'C', 'text': '到门口看看动静'},
                ],
            },
            'selection': {'segment_id': '', 'option_id': 'BEGIN'},
            'operation': None,
            'handoff': '',
            'resolution': {
                'category': 'SYSTEM', 'basis': '开场推进',
                'clock': {'day': 1, 'time': time_str, 'basis': '初始化时刻'},
                'events': [], 'memory': {'fact': '', 'transfers': {}, 'compact': ''},
                'conditions': None, 'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                'task': None, 'items': [],
            },
            'audit': {'required_reads_verified': True, 'origin': 'model', 'reservation': job['reservation']},
        }
        svc.store.submit(payload)
        complete_current_playback(svc)

    def _action_turn(self, svc, req_id, *, clock_time, messages, scene_state=None, conditions=None, day=1):
        files = svc.store._files()
        row = ir.segment(svc.root, files)
        option = next(o for o in (row.get('decision') or {}).get('options', []) if o['id'] == 'A')
        snap = svc.interaction_snapshot()
        sp.create(svc, {
            'request_id': req_id,
            'base_revision': snap['revision'],
            'save_epoch': snap['save_epoch'],
            'action': option['text'],
            'entry_mode': ir.MODE,
            'operation': None,
            'selection': {'segment_id': row['id'], 'option_id': 'A'},
            'model_key': None,
        })
        tasks = svc._read()
        job = tasks['jobs'][req_id]
        job['status'] = 'validating'
        svc._write(tasks)
        if conditions is None:
            conditions = {
                'intensity': 'A', 'effective_progress': True, 'scene': '徐家主宅',
                'npc': None, 'action_changed': True, 'stress_signals': 0, 'breakout_triggered': [],
            }
        resolution = {
            'category': 'A', 'basis': '测试结算', 'clock': {'day': day, 'time': clock_time, 'basis': '原地等待'},
            'events': [], 'memory': {'fact': '', 'transfers': {}, 'compact': ''},
            'conditions': conditions, 'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
            'task': None, 'items': [],
        }
        if scene_state:
            resolution['scene_state'] = scene_state
        payload = {
            'schema_version': 3,
            'entry_mode': ir.MODE,
            'request_id': req_id,
            'base_revision': job['working_revision'],
            'input': option['text'],
            'messages': messages,
            'decision': {
                'prompt': '屋里静下来，你准备做什么？',
                'options': [
                    {'id': 'A', 'text': '继续在原地等'},
                    {'id': 'B', 'text': '起身去倒杯水'},
                    {'id': 'C', 'text': '开口问一句'},
                ],
            },
            'selection': {'segment_id': row['id'], 'option_id': 'A'},
            'operation': None,
            'handoff': '',
            'resolution': resolution,
            'audit': {'required_reads_verified': True, 'origin': 'model', 'reservation': job['reservation']},
        }
        out = svc.store.submit(payload)
        complete_current_playback(svc)
        return out

    def test_18_eta_channel_end_to_end_lands_and_skips_director_roll(self):
        svc = ss.StoryService(self.tmp)
        self._begin_game(svc, time_str='18:30')
        # Make sure 徐念薇 is offstage in her studio and the player is waiting at home
        st, ms, _ = save_store.load_bundle(self.tmp)
        st['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '留在客厅等人'}
        st['presence']['徐念薇'] = {'location': '工作室', 'reason': '校外画室作画'}
        save_store.save_bundle(self.tmp, st, ms)
        self._action_turn(
            svc, 'xnw-eta-1', clock_time='18:40',
            messages=[{'kind': 'narration', 'speaker': '', 'text': '电话里二姐应了一声，说马上往回赶。'}],
            scene_state={'npc_arrivals': {'徐念薇': {'eta_min': 25, 'reason': '赶赴家宴'}}},
        )
        st_mid, _, _ = save_store.load_bundle(self.tmp)
        pend = st_mid['arrivals']['pending']
        self.assertEqual(len(pend), 1)
        self.assertEqual(pend[0]['who'], '徐念薇')
        self.assertEqual(pend[0]['dest'], '徐家主宅')
        self.assertEqual(pend[0]['eta'], {'day': 1, 'time': '19:05'})
        self.assertEqual(pend[0]['source'], 'story')

        # Advance past the ETA -> she lands, hi-res presence written
        self._action_turn(
            svc, 'xnw-eta-2', clock_time='19:10',
            messages=[{'kind': 'narration', 'speaker': '', 'text': '门外传来高跟鞋踩过石板的声音。'}],
        )
        st_land, _, _ = save_store.load_bundle(self.tmp)
        self.assertEqual(st_land['presence']['徐念薇']['location'], '徐家主宅')
        self.assertEqual(st_land['arrivals']['pending'], [])
        landed = [e for e in st_land['arrivals']['landed'] if e['who'] == '徐念薇']
        self.assertEqual(len(landed), 1)
        self.assertEqual(landed[0]['action_index'], st_land['runtime']['action_index'])

        # Next compiled packet skips the director roll entirely and carries arrival_now downstream
        snap = svc.interaction_snapshot()
        files = svc.store._files()
        row = ir.segment(svc.root, files)
        sp.create(svc, {
            'request_id': 'xnw-eta-3',
            'base_revision': snap['revision'],
            'save_epoch': snap['save_epoch'],
            'action': next(o for o in (row.get('decision') or {}).get('options', []) if o['id'] == 'A')['text'],
            'entry_mode': ir.MODE,
            'operation': None,
            'selection': {'segment_id': row['id'], 'option_id': 'A'},
            'model_key': None,
        })
        ctx = json.loads(svc._blob('xnw-eta-3', '.context.json').read_bytes())
        self.assertFalse((ctx.get('director_roll') or {}).get('triggered'), ctx.get('director_roll'))
        self.assertIn('徐念薇', ctx.get('cast', []))
        task = svc.claim({'model': {
            'key': '["CHAT","p","m"]', 'function_type': 'CHAT',
            'provider_id': 'p', 'provider_name': 'P', 'model_id': 'm',
            'pricing_configured': True,
        }})['task']
        mat = svc.material('xnw-eta-3', {
            'lease': task['lease'], 'chat_id': 'c1', 'participant_id': 'model:chat',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        delta = json.loads(mat['input_text'])
        self.assertIn('arrival_now', delta)
        self.assertEqual(delta['arrival_now']['entries'][0]['who'], '徐念薇')
        self.assertEqual(delta['arrival_now']['entries'][0]['source'], 'story')
        self.assertIn('不替玩家做决定', delta['arrival_now']['rule'])

    def test_19_arrivals_are_deterministic_and_whitelisted_in_view(self):
        st = save_store.default_state()
        st['arrivals'] = save_store.normalize_arrivals_state({
            'pending': [{'who': '徐念薇', 'dest': '徐家主宅', 'eta': {'day': 1, 'time': '19:00'},
                         'reason': '回家', 'source': 'story', 'set_at': {'day': 1, 'time': '18:40'}}],
        })
        mem_txt = save_store.render_memory_txt(st, save_store.default_layers())
        self.assertIn('【人物所在】', mem_txt)
        view = save_store.normalize_state(st)['arrivals']
        self.assertEqual(view['pending'][0]['who'], '徐念薇')
        self.assertEqual(view['landed'], [])


if __name__ == '__main__':
    unittest.main()
