"""Comprehensive offline regression & adversarial test suite for Adult Narrative & Sensory Immersion Plan (Batches 1-4)."""

import copy
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

import injection_core as ic
import interaction_runtime as ir
import round_runtime as rr
import save_store
import story_compiler as sc
import story_progression as sp
import story_service as ss


def _load_blindbox():
    spec = importlib.util.spec_from_file_location('blindbox_mod', str(ROOT / '存档开局随机盲盒.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_isolated_project(tmp_dir: Path) -> Path:
    proj = tmp_dir / 'proj'
    proj.mkdir(parents=True, exist_ok=True)
    for fname in (
        'save_store.py', 'round_runtime.py', 'injection_core.py',
        'interaction_runtime.py', 'story_progression.py', 'story_compiler.py',
        'story_service.py', 'relationship_query.py', 'voice_director.py',
        '存档开局随机盲盒.py', '存档清理器.py',
    ):
        src = ROOT / fname
        if src.is_file():
            shutil.copy2(src, proj / fname)
    shutil.copytree(ROOT / 'txt文件', proj / 'txt文件', ignore=shutil.ignore_patterns('.story-reading', 'image', 'audio'))
    (proj / '存档').mkdir(exist_ok=True)
    st = save_store.default_state()
    layers = {
        'version': save_store.MEMORY_SCHEMA_VERSION,
        'prologue_active': False,
        'next_anchor_seq': 1,
        'next_episode_seq': 1,
        'next_chronicle_seq': 1,
        'anchors': [],
        'resolved_anchors': [],
        'episodes': [],
        'pending_buffer': {'facts': [], 'location': '', 'sub_location': '', 'known_by': [], 'day': 1, 'time': ''},
        'chronicle': [],
    }
    save_store.save_bundle(proj, st, layers)
    (proj / 'data.json').write_text(json.dumps({
        'round': 0, 'sceneTitle': '徐家主宅', 'storyNodes': [], 'presence': {},
        'state_version': 0, 'interaction': {'count': 0, 'actions': 0, 'last_sequence': 0},
    }, ensure_ascii=False), encoding='utf-8')
    return proj


class SensoryNarrativeImmersionTests(unittest.TestCase):
    """Covers all 13 offline verification categories from Plan §17.1."""

    # ---- 1. All 12 prologues outfit consistency, expiration, reload, apron & Wanqing 36D ----
    def test_01_all_12_prologues_outfit_consistency_and_expiry(self):
        bb = _load_blindbox()
        conflict_targets = {
            'zhiyun_sunday_noon': ('沈知韫', '淡紫缎面居家服'),
            'duo_shen_su_tea': ('沈知韫', '淡紫细肩带缎面居家服'),
            'duo_xu_su_corridor': ('徐念薇', '浅蓝方领抽绳居家裙'),
        }
        with tempfile.TemporaryDirectory(prefix='sensory-p1-') as td:
            for sc_row in bb.SCENARIOS:
                sid = sc_row['id']
                proj = _make_isolated_project(Path(td) / sid)
                store = rr.RoundStore(proj)
                with store._locked():
                    bb.initialize_prologue(proj, f'req-{sid}', scenario_id=sid)
                st, layers, _ = save_store.load_bundle(proj)
                loc = st['presence']['徐志北']['location']
                wd, tm = bb.OPENING_TIMES[sid]
                clk = {'day': 1, 'time': tm}
                cast = [h for h in save_store.HEROINES if st['presence'].get(h, {}).get('location') == loc]
                mem_txt = save_store.render_memory_txt(st, layers)
                panel_lines = [ln for ln in mem_txt.splitlines() if ln.startswith('[')]
                view_state = {**st, 'location': loc, 'cast': cast, 'weekday': wd, 'panels': panel_lines}
                brief = sc.compile_state_qualitative_brief(
                    view_state, mem_txt, root=proj, daily_rotation_enabled=True, clock=clk,
                )
                proj_empty = {'text': '', 'selected': [], 'omitted_count': 0, 'index': [], 'required': [], 'current': '', 'transfers': {}}
                delta = json.loads(sc.build_user_delta(
                    proj, view_state, proj_empty, [], [], '继续', {'id': 'A', 'text': '继续'},
                    None, None, {'before': 100, 'kind': 'action'}, {'clock': clk, 'action_index': 0}, '',
                    include_full_anchor=True, mode='dual_stream_v2', weekday=wd,
                ))
                if sid in conflict_targets:
                    hname, expected_sub = conflict_targets[sid]
                    att = st['intimate']['attire'][hname]
                    self.assertIn(expected_sub, att['outfit'])
                    self.assertEqual(att['outfit_ctx']['text'], att['outfit'])
                    self.assertEqual(att['outfit_ctx']['nature'], 'home')
                    self.assertEqual(att['outfit_ctx']['day'], 1)
                    self.assertEqual(att['outfit_ctx']['loc'], loc)
                    self.assertIn(expected_sub, brief)
                    self.assertNotIn('白修身七分袖深V衬衫', brief)
                    # Same-day same-location daytime does NOT prematurely expire
                    st_same = copy.deepcopy(st)
                    reset_same = save_store.reconcile_attire_outfit_context(
                        st_same, root=proj, clock={'day': 1, 'time': '16:30'},
                    )
                    self.assertNotIn(hname, reset_same)
                    self.assertEqual(st_same['intimate']['attire'][hname]['outfit'], att['outfit'])
                    # Next day DOES expire back to default and removes outfit_ctx
                    st_next = copy.deepcopy(st)
                    reset_next = save_store.reconcile_attire_outfit_context(
                        st_next, root=proj, clock={'day': 2, 'time': '12:00'},
                    )
                    self.assertIn(hname, reset_next)
                    self.assertEqual(st_next['intimate']['attire'][hname]['outfit'], 'default')
                    self.assertNotIn('outfit_ctx', st_next['intimate']['attire'][hname])
                    # Moving to outer location on same day DOES expire
                    st_out = copy.deepcopy(st)
                    st_out['presence'][hname]['location'] = '公司' if hname == '沈知韫' else '大学'
                    reset_out = save_store.reconcile_attire_outfit_context(
                        st_out, root=proj, clock={'day': 1, 'time': '15:30'},
                    )
                    self.assertIn(hname, reset_out)
                    # daily_outfit_first_sight must NOT announce conflicting base set for hname
                    self.assertNotIn(hname, str(delta.get('daily_outfit_first_sight') or ''))
                if sid == 'duo_xu_su_corridor':
                    # Off-room Shen Zhiyun must NOT have an inferred opening outfit
                    self.assertEqual(st['intimate']['attire']['沈知韫']['outfit'], 'default')

        # T1-02: Xu Nianwei apron annotation stripped outside 工作室, kept inside 工作室
        st0 = save_store.default_state()
        r_mansion = save_store.resolve_heroine_active_outfit(
            st0, '徐念薇', root=ROOT, location='徐家主宅', clock={'day': 1, 'time': '23:40'},
        )
        r_studio = save_store.resolve_heroine_active_outfit(
            st0, '徐念薇', root=ROOT, location='工作室', clock={'day': 1, 'time': '20:30'},
        )
        self.assertNotIn('围裙', r_mansion['summary_line'])
        self.assertIn('围裙', r_studio['summary_line'])

        # T1-02: wanqing_pantry_caught action line drops duplicate 36D and adds 桃花眼
        _spk, act_line, _dlg = bb.OPENING_LINES['wanqing_pantry_caught']
        self.assertNotIn('36D', act_line)
        self.assertIn('桃花眼', act_line)

    # ---- 2. T1-03 Wash semantic matrix, local wipe, object wipe, and consecutive-turn exit dedup ----
    def test_02_wash_semantic_matrix_and_state_consequences(self):
        matrix = [
            ('苏婉青身上带着刚洗完澡的淡甜沐浴露味，坐在对面看你。', False, False),
            ('苏婉青身上带着刚洗完澡的暖甜水汽。', False, False),
            ('苏婉青手里拿着一瓶沐浴露。', False, False),
            ('苏婉青用沐浴露洗了个澡。', True, False),
            ('苏婉青拿毛巾擦净了桌子。', False, False),
            ('苏婉青擦干了杯子。', False, False),
            ('苏婉青拿湿巾擦了擦画笔。', False, False),
            ('苏婉青拿湿巾擦净了沙发。', False, False),
            ('苏婉青拿湿巾擦净自己的手指。', False, False),
            ('苏婉青擦净徐志北额角的汗。', False, False),
            ('苏婉青拿湿巾擦净腿侧水痕。', False, True),
            ('徐志北拿湿巾轻擦苏婉青腿侧水痕。', False, True),
            ('苏婉青走进浴室洗了个澡。', True, False),
            ('苏婉青走进浴室冲澡，出来时裹着浴巾。', True, False),
            ('苏婉青走进浴室洗澡，出来时发梢还带着沐浴露味。', True, False),
            ('苏婉青洗完澡走出浴室。', True, False),
            ('苏婉青刚洗完澡裹着浴巾走出浴室。', True, False),
            ('苏婉青刚沐浴完走出浴室。', True, False),
            ('苏婉青进浴室冲澡。', False, False),
            ('苏婉青正在冲洗全身。', True, False),
            ('苏婉青上午在公寓洗过澡。', False, False),
            ('苏婉青说她昨天洗了个澡。', False, False),
            ('苏婉青说等会儿再去洗澡。', False, False),
            ('苏婉青没洗澡。', False, False),
            ('如果苏婉青去洗澡。', False, False),
            ('苏婉青说沈知韫洗过澡。', False, False),
            ('苏婉青站在窗边，徐志北拿湿巾擦干了自己的汗。', False, False),
        ]
        for text, exp_wash, exp_wipe in matrix:
            facts = ic.action_facts([{'kind': 'narration', 'speaker': '', 'text': text}], ['苏婉青', '沈知韫'])
            got_wash = any(r['kind'] == 'wash' and r['heroine'] == '苏婉青' and r['occurred'] for r in facts)
            got_wipe = any(r['kind'] == 'local_wipe' and r['heroine'] == '苏婉青' and r['occurred'] for r in facts)
            self.assertEqual(got_wash, exp_wash, f'wash mismatch for: {text}')
            self.assertEqual(got_wipe, exp_wipe, f'local_wipe mismatch for: {text}')

        # State consequence: wiping a cup or bath-scent steam must NOT turn disheveled attire back to neat or wash buffs
        def _seed_state():
            st = save_store.default_state()
            st['intimate']['attire']['苏婉青']['state'] = 'disheveled'
            st['intimate']['traces']['苏婉青'] = [
                {'kind': '水痕', 'desc': '腿侧水痕', 'turns': 3, 'visible': True},
                {'kind': '汗息', 'desc': '锁骨薄汗', 'turns': 2, 'visible': True},
                {'kind': '腿软潮红', 'desc': '眼尾泛红', 'turns': 3, 'visible': True},
                {'kind': '体液残留', 'desc': '体内温热未散', 'turns': 5, 'visible': False},
            ]
            ic.upsert_state_buff(
                st, 'actor', '苏婉青',
                {'name': '持续_体液锁定', 'effect_id': 'fluid_lock', 'domain': 'physiology', 'tier': 'L2', 'turns': 16, 'decay_mode': 'global_turn', 'effect': '余韵未退'},
                clock={'day': 1, 'time': '20:00'},
            )
            ic.upsert_state_buff(
                st, 'actor', '苏婉青',
                {'name': '蚀骨温流', 'effect_id': 'topical_oil', 'domain': 'sensual', 'tier': 'L2', 'turns': 3, 'decay_mode': 'presence_or_clock', 'effect': '秘油皮下传导', 'washable': True},
                clock={'day': 1, 'time': '20:00'},
            )
            ic.upsert_state_buff(
                st, 'actor', '苏婉青',
                {'name': '沉烟惑心', 'effect_id': 'room_candle', 'domain': 'sensual', 'tier': 'L1', 'turns': 3, 'decay_mode': 'presence_or_clock', 'effect': '暖光香烛', 'washable': False},
                clock={'day': 1, 'time': '20:00'},
            )
            return st

        for safe_text in (
            '苏婉青擦干了杯子。',
            '苏婉青身上带着刚洗完澡的淡甜沐浴露味，坐在对面看你。',
            '苏婉青身上带着刚洗完澡的暖甜水汽。',
        ):
            st_safe = _seed_state()
            meta_safe = ic.advance_intimate_state(
                st_safe, {}, active_cast=['苏婉青'], prose_text=safe_text, category='A',
            )
            self.assertEqual(meta_safe['washed_heroines'], [], safe_text)
            self.assertEqual(st_safe['intimate']['attire']['苏婉青']['state'], 'disheveled', safe_text)

        # Local wipe clears real Chinese local skin traces ('水痕'/'汗息') WITHOUT full-body wash or attire reset
        st_wipe = _seed_state()
        meta_wipe = ic.advance_intimate_state(
            st_wipe, {}, active_cast=['苏婉青'],
            prose_text='苏婉青拿湿巾擦净腿侧水痕。', category='A',
        )
        self.assertEqual(meta_wipe['washed_heroines'], [])
        rem_kinds = {t['kind'] for t in st_wipe['intimate']['traces']['苏婉青']}
        self.assertNotIn('水痕', rem_kinds)
        self.assertNotIn('汗息', rem_kinds)
        self.assertIn('腿软潮红', rem_kinds)
        self.assertIn('体液残留', rem_kinds)
        self.assertEqual(st_wipe['intimate']['attire']['苏婉青']['state'], 'disheveled')

        # True full bath washes & decays fluid lock (16 -> 8) and clears washable buff
        st_bath = _seed_state()
        meta_bath = ic.advance_intimate_state(
            st_bath, {}, active_cast=['苏婉青'],
            prose_text='苏婉青走进浴室洗了个澡。', category='A',
        )
        self.assertEqual(meta_bath['washed_heroines'], ['苏婉青'])
        ic.apply_wash_buff_decay(st_bath, meta_bath['washed_heroines'])
        names_left = {b['name']: b['turns'] for b in st_bath['buffs']['actors']['苏婉青']}
        self.assertEqual(names_left.get('持续_体液锁定'), 8)
        self.assertNotIn('蚀骨温流', names_left)
        self.assertIn('沉烟惑心', names_left)

        # Consecutive-turn bath exit deduplication (including 刚沐浴完走出浴室): does NOT double-wash
        for exit_line in ('苏婉青洗完澡走出浴室。', '苏婉青刚沐浴完走出浴室。'):
            meta_exit_dup = ic.advance_intimate_state(
                st_bath, {}, active_cast=['苏婉青'],
                prose_text=exit_line, category='A',
                prev_washed=['苏婉青'],
            )
            self.assertEqual(meta_exit_dup['washed_heroines'], [], exit_line)

        # Fresh bath exit with NO prior wash -> settles once
        st_fresh_exit = _seed_state()
        meta_exit_fresh = ic.advance_intimate_state(
            st_fresh_exit, {}, active_cast=['苏婉青'],
            prose_text='苏婉青刚洗完澡裹着浴巾走出浴室。', category='A',
            prev_washed=[],
        )
        self.assertEqual(meta_exit_fresh['washed_heroines'], ['苏婉青'])

    # ---- 3. Non-home heroine first sight, multi-heroine attribution & gaze transfer ----
    def test_03_visual_focus_cue_attribution_and_negative_guards(self):
        # Clause-level attribution: gaze transfer (normal, pre-modifier, and pronoun) + no single-char '妈' leak
        hist_gaze = [{'sequence': 1, 'messages': [
            {'kind': 'narration', 'speaker': '', 'text': '沈知韫看着徐念薇微垂的眼尾和细腰，雪白的纸压在桌边，同学议论她是校花。'}
        ]}]
        cov_shen = sc._heroine_visual_coverage(hist_gaze, '沈知韫', current_cast=['沈知韫', '徐念薇'])
        cov_xu = sc._heroine_visual_coverage(hist_gaze, '徐念薇', current_cast=['沈知韫', '徐念薇'])
        self.assertFalse(cov_shen['has_face'])
        self.assertFalse(cov_shen['has_body'])
        self.assertTrue(cov_xu['has_face'])
        self.assertTrue(cov_xu['has_body'])

        hist_gaze_pre = [{'sequence': 1, 'messages': [
            {'kind': 'narration', 'speaker': '', 'text': '沈知韫看着微垂眼尾的徐念薇。'}
        ]}]
        self.assertTrue(sc._heroine_visual_coverage(hist_gaze_pre, '徐念薇', current_cast=['沈知韫', '徐念薇'])['has_face'])
        self.assertFalse(sc._heroine_visual_coverage(hist_gaze_pre, '沈知韫', current_cast=['沈知韫', '徐念薇'])['has_face'])

        hist_gaze_pron = [{'sequence': 1, 'messages': [
            {'kind': 'narration', 'speaker': '', 'text': '沈知韫看着她微垂的眼尾。'}
        ]}]
        self.assertFalse(sc._heroine_visual_coverage(hist_gaze_pron, '沈知韫', current_cast=['沈知韫', '徐念薇'])['has_face'])

        hist_dama = [{'sequence': 1, 'messages': [
            {'kind': 'narration', 'speaker': '', 'text': '保姆大妈皱起眉眼，提着水壶走进厨房。'}
        ]}]
        self.assertFalse(sc._heroine_visual_coverage(hist_dama, '沈知韫', current_cast=['沈知韫'])['has_face'])

        # H-04: "没回头" must NOT cancel back-turned guard, and heroine A's back-turn must NOT taint heroine B
        st_b = save_store.default_state()
        st_b['intimate']['present_actors'] = ['徐念薇']
        st_b['intimate']['room_confirmed'] = True
        self.assertEqual(
            sc._confirmed_visible_heroines(
                st_b, ['徐念薇'], '看着她', None,
                [{'sequence': 1, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '徐念薇背对着门口没回头。'}]}],
            ),
            [],
        )
        st_b2 = save_store.default_state()
        st_b2['intimate']['present_actors'] = ['沈知韫', '苏婉青']
        st_b2['intimate']['room_confirmed'] = True
        self.assertEqual(
            sc._confirmed_visible_heroines(
                st_b2, ['沈知韫', '苏婉青'], '进屋坐下', None,
                [{'sequence': 1, 'messages': [
                    {'kind': 'narration', 'speaker': '', 'text': '沈知韫背对着门口没回头，苏婉青正面对你递来茶杯。'}
                ]}],
            ),
            ['苏婉青'],
        )

        # H-03 & L-02: Real move_player -> Turn 2 incremental (include_full_anchor=False, scene_turns=2) MUST fire visual_focus_cue
        proj_e = {'text': '', 'selected': [], 'omitted_count': 0, 'index': [], 'required': [], 'current': '', 'transfers': {}}
        st_mv2 = save_store.default_state()
        st_mv2['intimate']['present_actors'] = ['徐念薇']
        st_mv2['intimate']['room_confirmed'] = True
        d_mv2 = json.loads(sc.build_user_delta(
            ROOT, {**st_mv2, 'location': '大学', 'cast': ['徐念薇'], 'panels': []}, proj_e,
            [{'sequence': 2, 'location': '大学', 'messages': [{'kind': 'narration', 'speaker': '', 'text': '你来到美院走廊，看见徐念薇站在画架旁。'}]}],
            [], '我走近一步问画稿的事', {'id': 'A', 'text': '问画稿'}, None, None,
            {'before': 100, 'kind': 'action'}, {'clock': {'day': 1, 'time': '15:10'}, 'action_index': 3}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周三',
            director_roll={'scene_turns_in_place': 2},
        ))
        self.assertIn('借徐念薇眼下的动作带出可见的脸部特征', d_mv2.get('visual_focus_cue', ''))

        # Multi-heroine disambiguation: ambiguous input -> silent; naming one heroine -> focuses that heroine
        st_multi = save_store.default_state()
        st_multi['intimate']['present_actors'] = ['沈知韫', '苏婉青']
        st_multi['intimate']['room_confirmed'] = True
        d_amb = json.loads(sc.build_user_delta(
            ROOT, {**st_multi, 'location': '徐家主宅', 'cast': ['沈知韫', '苏婉青'], 'panels': []}, proj_e,
            [], [], '坐下来喝茶', {'id': 'A', 'text': '喝茶'}, None, None,
            {'before': 100, 'kind': 'action'}, {'clock': {'day': 1, 'time': '15:00'}, 'action_index': 2}, '',
            include_full_anchor=True, mode='dual_stream_v2', weekday='周日',
        ))
        self.assertNotIn('visual_focus_cue', d_amb)
        d_one = json.loads(sc.build_user_delta(
            ROOT, {**st_multi, 'location': '徐家主宅', 'cast': ['沈知韫', '苏婉青'], 'panels': []}, proj_e,
            [], [], '把茶盏递给苏婉青', {'id': 'A', 'text': '递茶给苏婉青'}, None, None,
            {'before': 100, 'kind': 'action'}, {'clock': {'day': 1, 'time': '15:00'}, 'action_index': 2}, '',
            include_full_anchor=True, mode='dual_stream_v2', weekday='周日',
        ))
        self.assertIn('借苏婉青眼下的动作带出可见的脸部特征', d_one.get('visual_focus_cue', ''))

        # Object colors, keys at waist, plain smile, and campus rumor do NOT count as face/body
        hist_noise = [{'sequence': 2, 'messages': [
            {'kind': 'narration', 'speaker': '', 'text': '雪白的纸压在窗边，苏婉青笑了笑，摸了摸腰边的钥匙，旁人说她是公认的校花。'}
        ]}]
        cov_su = sc._heroine_visual_coverage(hist_noise, '苏婉青', current_cast=['苏婉青'])
        self.assertFalse(cov_su['has_face'])
        self.assertFalse(cov_su['has_body'])

        # Confirmed fresh room meet for each of the 3 non-home heroines triggers visual_focus_cue (42 chars)
        proj_e = {'text': '', 'selected': [], 'omitted_count': 0, 'index': [], 'required': [], 'current': '', 'transfers': {}}
        for h, loc in (('徐念薇', '大学'), ('苏婉青', '市中心顶层公寓'), ('沈知韫', '公司')):
            st = save_store.default_state()
            st['intimate']['present_actors'] = [h]
            st['intimate']['room_confirmed'] = True
            view_st = {**st, 'location': loc, 'cast': [h], 'panels': []}
            delta = json.loads(sc.build_user_delta(
                ROOT, view_st, proj_e,
                [{'sequence': 1, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '你推门进来。'}]}],
                [], f'我把东西递给{h}', {'id': 'A', 'text': '递物'}, None, None,
                {'before': 100, 'kind': 'action'}, {'clock': {'day': 1, 'time': '15:00'}, 'action_index': 2}, '',
                include_full_anchor=True, mode='dual_stream_v2', weekday='周三',
            ))
            cue = delta.get('visual_focus_cue', '')
            self.assertEqual(cue, f'借{h}眼下的动作带出可见的脸部特征、身形与衣料变化。写清过的只带新变化，别列清单。')
            self.assertLessEqual(len(cue), 85)

        # Already described both face and body -> silent
        st_done = save_store.default_state()
        st_done['intimate']['present_actors'] = ['徐念薇']
        st_done['intimate']['room_confirmed'] = True
        d_done = json.loads(sc.build_user_delta(
            ROOT, {**st_done, 'location': '大学', 'cast': ['徐念薇'], 'panels': []}, proj_e,
            [{'sequence': 1, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '徐念薇偏过瓜子脸，长裙贴出高挑清瘦的腰线。'}]}],
            [], '我递过水瓶', {'id': 'A', 'text': '递水'}, None, None,
            {'before': 100, 'kind': 'action'}, {'clock': {'day': 1, 'time': '15:00'}, 'action_index': 2}, '',
            include_full_anchor=True, mode='dual_stream_v2', weekday='周三',
        ))
        self.assertNotIn('visual_focus_cue', d_done)

        # Negative visibility guards: empty present_actors (both room_confirmed False & True),
        # move_player unconfirmed, remote inspect_deployed, phone, back-turned, refusal, stop, urgent, intimate
        neg_cases = [
            ('empty_unconfirmed', {'present_actors': [], 'room_confirmed': False}, '看看周围', None, [], None),
            ('empty_confirmed', {'present_actors': [], 'room_confirmed': True}, '看看周围', None, [], None),
            ('move_unconfirmed', {'present_actors': ['徐念薇'], 'room_confirmed': False}, '走去大学', {'code': 'move_player', 'destination': '大学'}, [], None),
            ('remote_device', {'present_actors': ['徐念薇'], 'room_confirmed': True}, '查看画面', {'code': 'inspect_deployed', 'item_id': 'ITEM-001'}, ['徐念薇'], None),
            ('phone_call', {'present_actors': ['沈知韫'], 'room_confirmed': True}, '对着电话问她方不方便', None, [], None),
            ('phone_mic', {'present_actors': ['沈知韫'], 'room_confirmed': True}, '隔着话筒问沈知韫什么时候回来', None, [], None),
            ('corridor_far', {'present_actors': ['徐念薇'], 'room_confirmed': True}, '听着走廊另一头传来的声音', None, [], None),
            ('last_turn_phone', {'present_actors': ['沈知韫'], 'room_confirmed': True}, '继续应了一声', None, [],
             [{'sequence': 1, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '听筒里传来沈知韫偏冷的声音。'}]}]),
            ('urgent_fire', {'present_actors': ['苏婉青'], 'room_confirmed': True}, '厨房着火了快跑', None, [], None),
            ('stopped', {'present_actors': ['苏婉青'], 'room_confirmed': True}, '停一下，我退开', None, [], None),
            ('intimate_active', {'present_actors': ['苏婉青'], 'room_confirmed': True, 'scene_active': True}, '继续', None, [], None),
            ('back_turned', {'present_actors': ['徐念薇'], 'room_confirmed': True}, '看着她', None, [],
             [{'sequence': 1, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '徐念薇背对着门口没回头。'}]}]),
            ('refused_last_turn', {'present_actors': ['徐念薇'], 'room_confirmed': True}, '我退后半步', None, [],
             [{'sequence': 1, 'messages': [{'kind': 'dialogue', 'speaker': '徐念薇', 'text': '别靠近，今天不想让人看。'}]}]),
        ]
        for label, intl_patch, txt, op, remotes, hist in neg_cases:
            st_n = save_store.default_state()
            st_n['intimate'].update(intl_patch)
            view_n = {**st_n, 'location': '工作室', 'cast': ['徐念薇', '沈知韫', '苏婉青'], 'panels': [], 'remote_vitals_targets': remotes}
            d_n = json.loads(sc.build_user_delta(
                ROOT, view_n, proj_e, hist or [], [], txt, {'id': 'A', 'text': txt}, op, None,
                {'before': 100, 'kind': 'action'}, {'clock': {'day': 1, 'time': '15:00'}, 'action_index': 2}, '',
                include_full_anchor=True, mode='dual_stream_v2', weekday='周三',
            ))
            self.assertNotIn('visual_focus_cue', d_n, f'Unexpected visual_focus_cue for negative case: {label}')

    # ---- 4. T3-01: 12-cell matrix (3 styles x 2 protocols x full/incremental) ----
    def test_04_styles_protocols_full_and_incremental_symmetry(self):
        st = save_store.default_state()
        st['intimate']['present_actors'] = ['沈知韫']
        st['intimate']['room_confirmed'] = True
        view_st = {**st, 'location': '公司', 'cast': ['沈知韫'], 'panels': []}
        proj = {'text': '', 'selected': [], 'omitted_count': 0, 'index': [], 'required': [], 'current': '', 'transfers': {}}
        for style in ('natural', 'faithful', 'silent'):
            for mode in ('dual_stream_v2', 'single_prefix_v2'):
                for full in (True, False):
                    delta = json.loads(sc.build_user_delta(
                        ROOT, view_st, proj, [], [], '看文件', {'id': 'A', 'text': '看文件'}, None, None,
                        {'before': 100, 'kind': 'action'}, {'clock': {'day': 1, 'time': '15:00'}, 'action_index': 2}, '',
                        include_full_anchor=full, mode=mode, protagonist_style=style, weekday='周二',
                        output_contract={'format': 'json'} if mode == 'single_prefix_v2' else None,
                    ))
                    if mode == 'dual_stream_v2':
                        ofmt = delta.get('output_format', '')
                        self.assertTrue(ofmt)
                        if full:
                            self.assertTrue(any(k in ofmt for k in ('视觉肉感', '视觉质感', '神态身形衣料')))
                        else:
                            self.assertIn('让人看清引起反应的神态、身形衣料或听清语气。', ofmt)
                        if style == 'silent':
                            self.assertIn('不输出[D:徐志北]', ofmt)
                    else:
                        self.assertNotIn('output_format', delta)
                        self.assertIn('sensory_settlement_guard', delta)
                        self.assertEqual(delta.get('output_contract'), {'format': 'json'})
                        if style == 'silent' and full:
                            z0 = sc.build_zone0_global(ROOT, mode='single_prefix_v2', protagonist_style='silent')
                            self.assertIn('kind=="dialogue"且speaker=="徐志北"', z0)

    # ---- 5. T4-01: Empty-reaction vs non-attraction vs sensory-present & cliché replacement ----
    def test_05_empty_reaction_and_cliche_replacement(self):
        # Empty protagonist attraction reaction across 2 turns + object color noise -> triggers cue
        h_empty = [
            {'sequence': 1, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '雪白的纸压在桌边，苏婉青走过来，你心跳加速。'}]},
            {'sequence': 2, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '她又停在你旁边，你喉结一滚、心头一热。'}]},
        ]
        cue = sc.analyze_recent_prose_rhythm(h_empty, current_cast=['苏婉青'], visible_heroines=['苏婉青'])
        self.assertIn('若眼前有具体诱因，写出她此刻的神态、身形衣料或语气变化。', cue)

        # Exercise / fear / anxiety / heroine's own heartbeat / cross-location / 2-heroine sensory present -> must NOT trigger
        h_run = [
            {'sequence': 1, 'location': '公司', 'messages': [{'kind': 'narration', 'speaker': '', 'text': '你跑步爬楼梯喘不过气，心跳加速。'}]},
            {'sequence': 2, 'location': '公司', 'messages': [{'kind': 'narration', 'speaker': '', 'text': '刚才受了惊吓，你心跳发重。'}]},
        ]
        self.assertNotIn('若眼前有具体诱因', sc.analyze_recent_prose_rhythm(h_run, current_cast=['苏婉青'], visible_heroines=['苏婉青']))

        h_heroine_hb = [
            {'sequence': 1, 'location': '市中心顶层公寓', 'messages': [{'kind': 'narration', 'speaker': '', 'text': '苏婉青心跳加速，手指按着杯沿。'}]},
            {'sequence': 2, 'location': '市中心顶层公寓', 'messages': [{'kind': 'narration', 'speaker': '', 'text': '她呼吸发烫，低头整理餐巾。'}]},
        ]
        self.assertNotIn('若眼前有具体诱因', sc.analyze_recent_prose_rhythm(h_heroine_hb, current_cast=['苏婉青'], visible_heroines=['苏婉青']))

        h_worry = [
            {'sequence': 1, 'location': '公司', 'messages': [{'kind': 'narration', 'speaker': '', 'text': '担心公司账目出事，你心跳漏了一拍。'}]},
            {'sequence': 2, 'location': '公司', 'messages': [{'kind': 'narration', 'speaker': '', 'text': '沈知韫仍在翻合同，你焦虑得呼吸发沉。'}]},
        ]
        self.assertNotIn('若眼前有具体诱因', sc.analyze_recent_prose_rhythm(h_worry, current_cast=['沈知韫'], visible_heroines=['沈知韫']))

        h_cross_loc = [
            {'sequence': 1, 'location': '公司', 'messages': [{'kind': 'narration', 'speaker': '', 'text': '沈知韫递过报表，你心跳加速。'}]},
            {'sequence': 2, 'location': '市中心顶层公寓', 'messages': [{'kind': 'narration', 'speaker': '', 'text': '苏婉青站在门边，你喉结一滚。'}]},
        ]
        self.assertNotIn('若眼前有具体诱因', sc.analyze_recent_prose_rhythm(h_cross_loc, current_cast=['苏婉青'], visible_heroines=['苏婉青']))

        h_two_h_ok = [
            {'sequence': 1, 'location': '徐家主宅', 'messages': [{'kind': 'narration', 'speaker': '', 'text': '沈知韫丹凤眼微挑，你心跳加速。'}]},
            {'sequence': 2, 'location': '徐家主宅', 'messages': [{'kind': 'narration', 'speaker': '', 'text': '苏婉青站在旁边，你喉结一滚。'}]},
        ]
        self.assertNotIn('若眼前有具体诱因', sc.analyze_recent_prose_rhythm(h_two_h_ok, current_cast=['沈知韫', '苏婉青'], visible_heroines=['沈知韫', '苏婉青']))

        # Repeated cliché motif gives positive replacement direction instead of "省去描写"
        h_cliche = [
            {'sequence': 1, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '苏婉青耳根一红，指尖微颤。'}]},
            {'sequence': 2, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '她耳垂泛红，耳根红透。'}]},
        ]
        c_rep = sc.analyze_recent_prose_rhythm(h_cliche, current_cast=['苏婉青'], visible_heroines=['苏婉青'])
        self.assertIn('换未写过的受力形变、衣料张力、近距温湿细节', c_rep)
        self.assertNotIn('没变化就接着办事', c_rep)
        self.assertNotIn('若眼前有具体诱因', c_rep)  # chooses at most one

    # ---- 6. T4-02: 10 sensory adversarial pairs (no false touch/wash/body_acts) + positive controls ----
    def test_06_sensory_prose_settlement_isolation(self):
        non_contact_samples = [
            '沈知韫俯身拿走文件，白衬衫在胸前撑出紧绷弧度，腰臀贴着黑包臀裙利落收束。',
            '苏婉青端着茶盘走近半步，身上带着刚洗完澡的淡甜沐浴露味，碎花睡裙在胸前撑得很满。',
            '徐念薇抬手把半马尾拢到耳后，冷白纤细的腕骨露出来，食指侧边那片薄茧看得很清楚。',
            '她弯腰拾起掉落的钢笔，领口晃出一道深白沟壑，你喉结滚了一下，手仍按在桌沿没动。',
            '客厅茶香混着刚切开的雪梨清气扑面而来，她把果盘放下便退回流理台边。',
            '微风把浅蓝长裙贴在她高挑清瘦的腰线上，裙摆掠过小腿，你站在两步外没有上前。',
            '她坐在对面轻声念完日期，尾音放得很轻，隔着宽大的餐桌看你。',
            '沈知韫桌下裹着超薄黑丝的脚尖在红底细跟里轻点地毯，神色从容地问起账目。',
            '苏婉青伸手拿毛巾擦干了杯子，低头理平微皱的袖口。',
            '你的视线在她微微泛红的耳垂停了一瞬，心跳发重，很快移回文件页脚。',
        ]
        for sample in non_contact_samples:
            facts = ic.action_facts([{'kind': 'narration', 'speaker': '', 'text': sample}], ['沈知韫', '苏婉青', '徐念薇'])
            bad = [r for r in facts if r['kind'] in ('touch', 'wash', 'peak') and r['occurred']]
            self.assertEqual(bad, [], f'False settlement fact {bad} on sensory prose: {sample}')
            st_iso = save_store.default_state()
            st_iso['intimate']['attire']['苏婉青']['state'] = 'disheveled'
            meta_iso = ic.advance_intimate_state(
                st_iso, {}, active_cast=['沈知韫', '苏婉青', '徐念薇'], prose_text=sample, category='A',
            )
            self.assertEqual(meta_iso['washed_heroines'], [], f'False wash in advance_intimate_state: {sample}')
            if '理平微皱的袖口' not in sample:
                self.assertEqual(st_iso['intimate']['attire']['苏婉青']['state'], 'disheveled', f'False attire reset: {sample}')

        # Positive controls still detected accurately
        pos_touch = ic.action_facts(
            [{'kind': 'action', 'speaker': '徐志北', 'text': '你伸手握住徐念薇偏凉的手腕，指腹擦过她食指侧的薄茧。'}],
            ['徐念薇'],
        )
        self.assertTrue(any(r['kind'] == 'touch' and r['heroine'] == '徐念薇' and r['occurred'] for r in pos_touch))

        # Stage 2 static prompt strictly <= 10570 (+0 static chars) & dynamic sensory_settlement_guard present
        st = save_store.default_state()
        spec = sc.build_settlement_spec(
            ROOT, {**st, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': []}, {}, '继续',
            {'id': 'A', 'text': '继续'}, None, None, {'kind': 'action'}, {'clock': {'day': 1, 'time': '15:00'}, 'action_index': 1},
            '', {'kind': 'action'}, {}, None,
        )
        self.assertLessEqual(len(spec['system_prompt']), 10570)
        self.assertIn('sensory_settlement_guard', spec['user_context'])

    # ---- 7. Long-save 14-turn truncation & retry determinism ----
    def test_07_long_save_truncation_and_retry_determinism(self):
        st = save_store.default_state()
        st['intimate']['present_actors'] = ['苏婉青']
        st['intimate']['room_confirmed'] = True
        # Simulated Turn 14: scene_turns=4 in same room after 6-turn window truncation -> must NOT nag first-sight
        hist6 = [
            {'sequence': i, 'messages': [{'kind': 'narration', 'speaker': '', 'text': f'第{i}幕，苏婉青递来账单。'}]}
            for i in range(8, 14)
        ]
        view_st = {**st, 'location': '市中心顶层公寓', 'cast': ['苏婉青'], 'panels': []}
        d1 = json.loads(sc.build_user_delta(
            ROOT, view_st, {}, hist6, [], '看账单', {'id': 'A', 'text': '看账单'}, None, None,
            {'before': 100, 'kind': 'action'}, {'clock': {'day': 3, 'time': '20:00'}, 'action_index': 14}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周四',
            director_roll={'scene_turns_in_place': 4},
        ))
        self.assertNotIn('visual_focus_cue', d1)
        # Same input retry produces identical output (determinism)
        d2 = json.loads(sc.build_user_delta(
            ROOT, view_st, {}, hist6, [], '看账单', {'id': 'A', 'text': '看账单'}, None, None,
            {'before': 100, 'kind': 'action'}, {'clock': {'day': 3, 'time': '20:00'}, 'action_index': 14}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周四',
            director_roll={'scene_turns_in_place': 4},
        ))
        self.assertEqual(d1, d2)

        # Turn 14 late arrival (arrival_now) -> fires visual_focus_cue for the newly arrived heroine
        st_arr = save_store.default_state()
        st_arr['intimate']['present_actors'] = ['苏婉青', '徐念薇']
        st_arr['intimate']['room_confirmed'] = True
        st_arr['arrivals'] = save_store.normalize_arrivals_state({
            'landed': [{'who': '徐念薇', 'dest': '市中心顶层公寓', 'action_index': 14, 'source': 'story', 'reason': '送画稿'}],
        })
        d_arr = json.loads(sc.build_user_delta(
            ROOT, {**st_arr, 'location': '市中心顶层公寓', 'cast': ['苏婉青', '徐念薇'], 'panels': []}, {}, hist6, [],
            '迎上去接过画稿', {'id': 'A', 'text': '迎上去'}, None, None,
            {'before': 100, 'kind': 'action'}, {'clock': {'day': 3, 'time': '20:10'}, 'action_index': 14}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周四',
            director_roll={'scene_turns_in_place': 4},
        ))
        self.assertIn('借徐念薇眼下的动作带出可见的脸部特征', d_arr.get('visual_focus_cue', ''))

    # ---- 8. Audit regressions: opening outfit + accessory overlay, daily_outfit gates, budgets, scenario validation ----
    def test_08_opening_accessory_overlay_daily_gates_and_budgets(self):
        # M-03: Equipping a non-outer custom accessory on top of active opening_outfits must keep the opening home outfit
        opening = _load_blindbox()
        with tempfile.TemporaryDirectory() as tmp:
            proj = _make_isolated_project(Path(tmp))
            opening.initialize_prologue(proj, 'req-m03', scenario_id='zhiyun_sunday_noon')
            st, _, _ = save_store.load_bundle(proj)
            acc = ic.add_owned_wardrobe_item(st, '沈知韫', {
                'id': 'ITEM-ACC1', 'name': '珍珠锁骨链',
                'wardrobe': {'slot': 'neck', 'layer': 'outer', 'boldness': 1, 'public_ok': True, 'sensory_tags': ['温润珠光']},
            })
            ic.equip_wardrobe_item(st, '沈知韫', acc['id'], record_just_equipped=False)
            res = save_store.resolve_heroine_active_outfit(
                st, '沈知韫', root=proj, location='徐家主宅', clock=st['runtime']['clock'],
            )
            self.assertIn('淡紫缎面居家服与露趾拖鞋', res['observable_summary'])
            self.assertIn('珍珠锁骨链', res['observable_summary'])
            self.assertNotIn('白修身七分袖深V衬衫', res['observable_summary'])
            self.assertNotIn('黑漆皮红底尖头高跟鞋', res['observable_summary'])

        # M-04 & L-04: daily_outfit_first_sight blocked on inspect_deployed / unconfirmed move_player / phone / back-turned
        # and wardrobe_just_equipped blocks visual_focus_cue
        st_fs = save_store.default_state()
        st_fs['intimate']['present_actors'] = ['沈知韫']
        st_fs['intimate']['room_confirmed'] = True
        st_fs['intimate']['daily_outfit']['沈知韫']['outer_id'] = 'sz_outer_02'
        st_fs['intimate']['daily_outfit']['沈知韫']['announced_key'] = ''
        proj_e = {'text': '', 'selected': [], 'omitted_count': 0, 'index': [], 'required': [], 'current': '', 'transfers': {}}
        for op_c, txt_c, hist_c in (
            ({'code': 'inspect_deployed', 'item_id': 'ITEM-1'}, '查看画面', []),
            (None, '隔着话筒问沈知韫', []),
            (None, '看着她', [{'sequence': 1, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '沈知韫背对着门口没回头。'}]}]),
        ):
            d_blk = json.loads(sc.build_user_delta(
                ROOT, {**st_fs, 'location': '公司', 'cast': ['沈知韫'], 'panels': []}, proj_e, hist_c, [],
                txt_c, {'id': 'A', 'text': txt_c}, op_c, None,
                {'before': 100, 'kind': 'action'}, {'clock': {'day': 2, 'time': '10:00'}, 'action_index': 2}, '',
                include_full_anchor=True, mode='dual_stream_v2', weekday='周二',
            ))
            self.assertNotIn('daily_outfit_first_sight', d_blk)

        # L-04: wardrobe_just_equipped blocks visual_focus_cue from stacking on the same heroine
        st_je = save_store.default_state()
        st_je['intimate']['present_actors'] = ['沈知韫']
        st_je['intimate']['room_confirmed'] = True
        je_item = ic.add_owned_wardrobe_item(st_je, '沈知韫', {
            'id': 'ITEM-JE1', 'name': '酒红真丝开衫',
            'wardrobe': {'slot': 'outer', 'layer': 'outer', 'boldness': 1, 'public_ok': True, 'sensory_tags': ['柔滑真丝']},
        })
        ic.equip_wardrobe_item(st_je, '沈知韫', je_item['id'], record_just_equipped=True)
        d_je = json.loads(sc.build_user_delta(
            ROOT, {**st_je, 'location': '公司', 'cast': ['沈知韫'], 'panels': []}, proj_e, [], [],
            '坐下聊工作', {'id': 'A', 'text': '聊工作'}, None, None,
            {'before': 100, 'kind': 'action'}, {'clock': {'day': 2, 'time': '10:00'}, 'action_index': 2}, '',
            include_full_anchor=True, mode='dual_stream_v2', weekday='周二',
        ))
        self.assertIn('wardrobe_just_equipped', d_je)
        self.assertNotIn('visual_focus_cue', d_je)

        # L-03: _validate_scenario rejects off-room opening_outfits
        bad_sc = copy.deepcopy(opening.SCENARIOS[0])
        bad_sc['opening_outfits'] = {'苏婉青': {'outfit': '居家裙', 'nature': 'home'}}
        with self.assertRaises(ValueError):
            opening._validate_scenario(bad_sc)

        # §17.1 #11: Static prompt budgets
        for style in ('natural', 'faithful', 'silent'):
            z0_d = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style=style)
            self.assertLess(len(z0_d), 8500)
        st_bud = save_store.default_state()
        st_bud['cast'] = list(save_store.HEROINES)
        st_bud['panels'] = []
        st_bud['location'] = '公司'
        self.assertLess(len(sc.build_zone1_scene(ROOT, st_bud, '', mode='dual_stream_v2')), 6400)
        self.assertLess(len(sc.build_zone1_scene(ROOT, st_bud, '', mode='single_prefix_v2')), 8500)
        st_bud['location'] = '徐家主宅'
        self.assertLess(len(sc.build_zone1_scene(ROOT, st_bud, '', mode='dual_stream_v2')), 7100)
        self.assertLess(len(sc.build_zone1_scene(ROOT, st_bud, '', mode='single_prefix_v2')), 8500)

    def test_09_body_lens_cue_pacing_rotation_wardrobe_filter_and_cliche_avoidance(self):
        proj_e = {'text': '', 'selected': [], 'omitted_count': 0, 'index': [], 'required': [], 'current': '', 'transfers': {}}
        st = save_store.default_state()
        st['intimate']['present_actors'] = ['沈知韫']
        st['intimate']['room_confirmed'] = True
        view_base = {**st, 'location': '公司', 'cast': ['沈知韫'], 'panels': []}
        hist_t1 = [{
            'sequence': 1,
            'messages': [
                {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫眉眼冷淡，修身衬衫勾出纤腰曲线，高跟鞋尖轻晃，脚踝白皙。'},
            ],
        }]

        # 1. Turn 1 fresh meet uses visual_focus_cue and MUST NOT stack body_lens_cue
        d1 = json.loads(sc.build_user_delta(
            ROOT, view_base, proj_e, [], [], '坐下说话', {'id': 'A', 'text': '坐下'},
            None, None, {'before': 100, 'kind': 'action'}, {'clock': {'day': 2, 'time': '10:00'}, 'action_index': 1}, '',
            include_full_anchor=True, mode='dual_stream_v2', weekday='周二',
            director_roll={'triggered': False, 'scene_turns_in_place': 1},
        ))
        self.assertIn('visual_focus_cue', d1)
        self.assertNotIn('body_lens_cue', d1)

        # 2. Turn 2 & Turn 3 plain chat stay silent (balanced pacing, no spam)
        for turn_n in (2, 3):
            dn = json.loads(sc.build_user_delta(
                ROOT, view_base, proj_e, hist_t1, [], '聊一下季度报表', {'id': 'A', 'text': '聊报表'},
                None, None, {'before': 100, 'kind': 'action'}, {'clock': {'day': 2, 'time': '10:15'}, 'action_index': turn_n}, '',
                include_full_anchor=False, mode='dual_stream_v2', weekday='周二',
                director_roll={'triggered': False, 'scene_turns_in_place': turn_n},
            ))
            self.assertNotIn('body_lens_cue', dn)

        # 3. Turn 4 rhythm anchor fires body_lens_cue and avoids overused legs/feet cliché
        hist_feet_heavy = [
            {'sequence': 1, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '沈知韫的脚踝与高跟鞋尖在桌下轻晃。'}]},
            {'sequence': 2, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '黑丝小腿交叠，鞋尖微微点地。'}]},
            {'sequence': 3, 'messages': [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '把文件放桌上吧。'}]},
        ]
        d4 = json.loads(sc.build_user_delta(
            ROOT, view_base, proj_e, hist_feet_heavy, [], '继续看报表', {'id': 'A', 'text': '继续看报表'},
            None, None, {'before': 100, 'kind': 'action'}, {'clock': {'day': 2, 'time': '10:30'}, 'action_index': 4}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周二',
            director_roll={'triggered': False, 'scene_turns_in_place': 4},
        ))
        cue4 = d4.get('body_lens_cue', '')
        self.assertIn('【镜头切面·沈知韫】', cue4)
        self.assertNotIn('黑丝绷紧', cue4)
        self.assertIn('本拍换切面勿复读', cue4)

        # 4. Home sleepwear filters out formal heels/stockings lens while still emitting a compatible home lens
        hist_quiet_last = [
            *hist_t1,
            {'sequence': 2, 'messages': [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '把灯关小一点。'}]},
        ]
        st_home = copy.deepcopy(st)
        st_home['intimate']['attire']['沈知韫'] = {'outfit': '重磅真丝睡袍', 'state': 'neat', 'gifted_items': []}
        for day_i in range(1, 8):
            dh = json.loads(sc.build_user_delta(
                ROOT, {**st_home, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': []},
                proj_e, hist_quiet_last, [], '聊聊天', {'id': 'A', 'text': '聊聊天'},
                None, None, {'before': 100, 'kind': 'action'}, {'clock': {'day': day_i, 'time': '22:00'}, 'action_index': 4}, '',
                include_full_anchor=False, mode='dual_stream_v2', weekday='周二',
                director_roll={'triggered': False, 'scene_turns_in_place': 4},
            ))
            self.assertIn('【镜头切面·沈知韫】', dh.get('body_lens_cue', ''))
            self.assertNotIn('超薄黑丝', dh.get('body_lens_cue', ''))

        # 5. Adversarial checks: non-kinetic compounds ('解释'/'解决') & negations ('不要靠近'/'别回头') do NOT trigger Turn 3 kinetic cue
        for neg_txt in ('向她解释一下今天的安排', '我们一起解决这个合同问题', '不要靠近她', '别回头看她'):
            d_neg = json.loads(sc.build_user_delta(
                ROOT, view_base, proj_e, hist_quiet_last, [], neg_txt, {'id': 'A', 'text': neg_txt},
                None, None, {'before': 100, 'kind': 'action'}, {'clock': {'day': 2, 'time': '10:20'}, 'action_index': 3}, '',
                include_full_anchor=False, mode='dual_stream_v2', weekday='周二',
                director_roll={'triggered': False, 'scene_turns_in_place': 3},
            ))
            self.assertNotIn('body_lens_cue', d_neg, f'False kinetic trigger on: {neg_txt}')

        # Back-to-back fatigue guard suppresses rhythm Turn 4 when Turn 3 already had rich body+sensory prose
        d_b2b = json.loads(sc.build_user_delta(
            ROOT, view_base, proj_e, hist_t1, [], '继续说话', {'id': 'A', 'text': '继续说话'},
            None, None, {'before': 100, 'kind': 'action'}, {'clock': {'day': 2, 'time': '10:30'}, 'action_index': 4}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周二',
            director_roll={'triggered': False, 'scene_turns_in_place': 4},
        ))
        self.assertNotIn('body_lens_cue', d_b2b)

        # Nude attire filters out clothed-fabric cues; 徐念薇 at 公司 never gets studio-only props ('画具'/'松节油')
        st_nude = copy.deepcopy(st)
        st_nude['intimate']['attire']['沈知韫'] = {'outfit': '', 'state': 'nude', 'gifted_items': []}
        for day_i in range(1, 6):
            dnude = json.loads(sc.build_user_delta(
                ROOT, {**st_nude, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': []},
                proj_e, hist_quiet_last, [], '看着她', {'id': 'A', 'text': '看着她'},
                None, None, {'before': 100, 'kind': 'action'}, {'clock': {'day': day_i, 'time': '22:30'}, 'action_index': 4}, '',
                include_full_anchor=False, mode='dual_stream_v2', weekday='周二',
                director_roll={'triggered': False, 'scene_turns_in_place': 4},
            ))
            cue_n = dnude.get('body_lens_cue', '')
            self.assertIn('【镜头切面·沈知韫】', cue_n)
            self.assertNotIn('真丝领口', cue_n)
            self.assertNotIn('衣料或系带', cue_n)

        st_wei = save_store.default_state()
        st_wei['intimate']['present_actors'] = ['徐念薇']
        st_wei['intimate']['room_confirmed'] = True
        hist_wei_q = [{'sequence': 1, 'messages': [{'kind': 'dialogue', 'speaker': '徐念薇', 'text': '说正事。'}]}]
        for day_i in range(1, 7):
            dwei = json.loads(sc.build_user_delta(
                ROOT, {**st_wei, 'location': '公司', 'cast': ['徐念薇'], 'panels': []},
                proj_e, hist_wei_q, [], '聊工作', {'id': 'A', 'text': '聊工作'},
                None, None, {'before': 100, 'kind': 'action'}, {'clock': {'day': day_i, 'time': '15:00'}, 'action_index': 4}, '',
                include_full_anchor=False, mode='dual_stream_v2', weekday='周二',
                director_roll={'triggered': False, 'scene_turns_in_place': 4},
            ))
            cue_w = dwei.get('body_lens_cue', '')
            self.assertNotIn('画具', cue_w)
            self.assertNotIn('松节油', cue_w)

        # 6. Negative guards: contact_stopped or intimate_active suppress body_lens_cue
        d_stop = json.loads(sc.build_user_delta(
            ROOT, view_base, proj_e, hist_quiet_last, [], '停一下，先休息', {'id': 'CUSTOM', 'text': '停一下'},
            None, None, {'before': 100, 'kind': 'action'}, {'clock': {'day': 2, 'time': '10:30'}, 'action_index': 4}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周二',
            director_roll={'triggered': False, 'scene_turns_in_place': 4},
        ))
        self.assertNotIn('body_lens_cue', d_stop)

        st_intl = copy.deepcopy(st)
        st_intl['intimate']['scene_active'] = True
        d_intl = json.loads(sc.build_user_delta(
            ROOT, {**st_intl, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': []},
            proj_e, hist_quiet_last, [], '继续贴近', {'id': 'B', 'text': '继续贴近'},
            None, None, {'before': 100, 'kind': 'action'}, {'clock': {'day': 2, 'time': '22:30'}, 'action_index': 4}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周二',
            director_roll={'triggered': False, 'scene_turns_in_place': 4},
        ))
        self.assertNotIn('body_lens_cue', d_intl)

    def test_10_sparse_opportunity_cooldown_and_wardrobe_physics(self):
        proj_e = {'text': '', 'selected': [], 'omitted_count': 0, 'index': [], 'required': [], 'current': '', 'transfers': {}}
        st = save_store.default_state()
        st['intimate']['present_actors'] = ['徐念薇']
        st['intimate']['room_confirmed'] = True
        view_wei = {
            **st,
            'location': '工作室',
            'cast': ['徐念薇'],
            'panels': ['[徐念薇] 好感 60 | 羞耻 88 | 堕落 5 | 欲望 55 | 体力 95'],
        }
        hist_quiet2 = [
            {'sequence': 1, 'messages': [{'kind': 'dialogue', 'speaker': '徐念薇', 'text': '先把画框挪到窗边。'}]},
            {'sequence': 2, 'messages': [{'kind': 'dialogue', 'speaker': '徐念薇', 'text': '光线差不多了。'}]},
        ]
        # 1. State undertow (desire>=45) with 2 visually quiet turns unlocks Turn 3 lens for 徐念薇 (face/hand focus, no 点到即止)
        d3 = json.loads(sc.build_user_delta(
            ROOT, view_wei, proj_e, hist_quiet2, [], '坐下陪她聊画展', {'id': 'A', 'text': '聊画展'},
            None, None, {'before': 100, 'kind': 'action'}, {'clock': {'day': 2, 'time': '18:00'}, 'action_index': 3}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周二',
            director_roll={'triggered': False, 'scene_turns_in_place': 3},
        ))
        cue_wei = d3.get('body_lens_cue', '')
        self.assertIn('【镜头切面·徐念薇】', cue_wei)
        self.assertNotIn('点到即止', cue_wei)
        self.assertIn('无自然空当直接跳过推进对话', cue_wei)

        # 2. Undertow respects 2-turn quiet cooldown when Turn 1 already had rich body prose
        hist_body_t1 = [
            {'sequence': 1, 'messages': [{'kind': 'action', 'speaker': '徐念薇', 'text': '徐念薇抬手拢发，冷白纤细的腕骨和锁骨在薄衫下很清晰。'}]},
            {'sequence': 2, 'messages': [{'kind': 'dialogue', 'speaker': '徐念薇', 'text': '把水杯放那边就行。'}]},
        ]
        d3_cool = json.loads(sc.build_user_delta(
            ROOT, view_wei, proj_e, hist_body_t1, [], '聊一下下周画展', {'id': 'A', 'text': '聊画展'},
            None, None, {'before': 100, 'kind': 'action'}, {'clock': {'day': 2, 'time': '18:10'}, 'action_index': 3}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周二',
            director_roll={'triggered': False, 'scene_turns_in_place': 3},
        ))
        self.assertNotIn('body_lens_cue', d3_cool)

        # 3. Wardrobe pool has valid non-empty visual_physics across all 21 outfits without banned jargon/sizes/time hardcoding
        pool = json.loads((ROOT / 'txt文件' / '女主常服衣橱池.json').read_text(encoding='utf-8'))
        total_outfits = 0
        for h_name in ('沈知韫', '苏婉青', '徐念薇'):
            for bucket in ('outer', 'home'):
                for item in pool['heroines'][h_name][bucket]:
                    total_outfits += 1
                    vp = str(item.get('visual_physics') or '').strip()
                    self.assertTrue(len(vp) >= 12, f'Missing/short visual_physics on {item.get("id")}')
                    self.assertNotIn('36D', vp)
                    self.assertNotIn('胸乳', vp)
                    self.assertNotIn('深夜灯光', vp)
                    if h_name == '徐念薇' and bucket == 'outer':
                        self.assertNotIn('画具', vp)
                        self.assertNotIn('松节油', vp)
        self.assertEqual(total_outfits, 21)

        # 4. Opening loungewear outfit MUST NOT leak daytime outer visual_physics (e.g. 黑丝/包臀裙) in _build_body_lens_cue
        st_open = save_store.default_state()
        st_open['intimate']['present_actors'] = ['沈知韫']
        st_open['intimate']['room_confirmed'] = True
        st_open['intimate']['attire']['沈知韫'] = {'outfit': '淡紫缎面居家服与露趾拖鞋', 'state': 'neat', 'gifted_items': []}
        for turn_i in (4, 7, 10):
            d_open = json.loads(sc.build_user_delta(
                ROOT, {**st_open, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': []},
                proj_e, hist_quiet2, [], '聊聊午饭', {'id': 'A', 'text': '聊午饭'},
                None, None, {'before': 100, 'kind': 'action'}, {'clock': {'day': 1, 'time': '12:30'}, 'action_index': turn_i}, '',
                include_full_anchor=False, mode='dual_stream_v2', weekday='周日',
                director_roll={'triggered': False, 'scene_turns_in_place': turn_i},
            ))
            cue_o = d_open.get('body_lens_cue', '')
            self.assertNotIn('超薄黑丝', cue_o)
            self.assertNotIn('红底细跟', cue_o)
            self.assertNotIn('包臀裙落座紧箍', cue_o)

        # 5. Unseen concealed underwear (protagonist_knows_worn=False) MUST NOT trigger undertow; known underwear CAN
        st_und = save_store.default_state()
        st_und['intimate']['present_actors'] = ['苏婉青']
        st_und['intimate']['room_confirmed'] = True
        st_und['intimate']['wardrobe']['苏婉青']['owned'] = [{
            'id': 'W-TEST-1', 'name': '蕾丝透纱底裤',
            'wardrobe': {'slot': 'panties', 'layer': 'under', 'concealable': True, 'boldness': 3},
            'followup': {'reveal': {'protagonist_knows_worn': False}},
        }]
        st_und['intimate']['wardrobe']['苏婉青']['equipped']['panties'] = 'W-TEST-1'
        self.assertFalse(sc._has_daily_undertow_window(st_und, '苏婉青', hist_quiet2, current_cast=['苏婉青']))
        st_und['intimate']['wardrobe']['苏婉青']['owned'][0]['followup']['reveal']['protagonist_knows_worn'] = True
        self.assertTrue(sc._has_daily_undertow_window(st_und, '苏婉青', hist_quiet2, current_cast=['苏婉青']))

        # 6. Fatigue cooldown triggers across ALL 15 lenses (including face/proximity lenses) AND across multi-heroine turns
        for h_chk, lenses in sc._HEROINE_SENSORY_LENSES.items():
            for ln in lenses:
                t_verb = {'sequence': 1, 'messages': [{'kind': 'action', 'speaker': h_chk, 'text': ln['cue']}]}
                self.assertTrue(
                    sc._turn_has_visual_lens_coverage(t_verb, [h_chk], current_cast=[h_chk]),
                    f'Cooldown missed verbatim lens: {h_chk}/{ln["id"]}',
                )
        st_duo = save_store.default_state()
        st_duo['intimate']['present_actors'] = ['沈知韫', '苏婉青']
        st_duo['intimate']['room_confirmed'] = True
        hist_shen_hit = [{'sequence': 3, 'messages': [{'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫交叠双腿，包臀裙绷出腰臀曲线，高跟鞋尖轻晃。'}]}]
        d_duo_cool = json.loads(sc.build_user_delta(
            ROOT, {**st_duo, 'location': '徐家主宅', 'cast': ['沈知韫', '苏婉青'], 'panels': []},
            proj_e, hist_shen_hit, [], '继续聊天', {'id': 'A', 'text': '聊天'},
            None, None, {'before': 100, 'kind': 'action'}, {'clock': {'day': 2, 'time': '16:00'}, 'action_index': 4}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周二',
            director_roll={'triggered': False, 'scene_turns_in_place': 4},
        ))
        self.assertNotIn('body_lens_cue', d_duo_cool)

        # 7. daily_outfit_first_sight suppresses nude/half_undressed and strips visual_physics on custom outer
        st_nude_fs = save_store.default_state()
        st_nude_fs['intimate']['present_actors'] = ['沈知韫']
        st_nude_fs['intimate']['room_confirmed'] = True
        st_nude_fs['intimate']['attire']['沈知韫'] = {'outfit': 'default', 'state': 'nude', 'gifted_items': []}
        d_nude_fs = json.loads(sc.build_user_delta(
            ROOT, {**st_nude_fs, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': []},
            proj_e, hist_shen_hit, [], '说话', {'id': 'A', 'text': '说话'},
            None, None, {'before': 100, 'kind': 'action'}, {'clock': {'day': 2, 'time': '22:00'}, 'action_index': 2}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周二',
        ))
        self.assertNotIn('daily_outfit_first_sight', d_nude_fs)

    def test_11_intimate_four_stage_lens_and_high_depravity_vocal_gate(self):
        proj_e = {'text': '', 'selected': [], 'omitted_count': 0, 'index': [], 'required': [], 'current': '', 'transfers': {}}
        # 1. Intimate 4-stage lens switches S1 -> S2 -> S3 -> S4 and stays strictly orthogonal to body_lens_cue
        stage_cases = [
            ('S1', '隔衣挑逗与边界撕裂', 'neat', 10, 10, '搂住她纤腰贴近耳侧'),
            ('S2', '剥衣露肉与躯体显影', 'half_undressed', 25, 25, '解开她的衣扣褪下外衣'),
            ('S3', '器官直触与进入磨合', 'nude', 60, 40, '掰开腿根扶着龟头慢慢顶进湿热穴口'),
            ('S4', '深度抽插与高潮释放', 'nude', 85, 80, '掐紧腰臀加速抽插深顶'),
        ]
        for _sk, label, att_st, wet_v, org_v, act_txt in stage_cases:
            st = save_store.default_state()
            st['intimate']['scene_active'] = True
            st['intimate']['room_confirmed'] = True
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['present_actors'] = ['徐念薇']
            st['intimate']['attire']['徐念薇']['state'] = att_st
            st['intimate']['wetness']['徐念薇'] = wet_v
            view = {
                **st,
                'location': '工作室',
                'cast': ['徐念薇'],
                'panels': [
                    '[系统宿主] 体力 95 | 积分 50 | 经验值 0 | 魅力 75 | 商业嗅觉 40',
                    f'[徐念薇] 好感 70 | 羞耻 60 | 堕落 20 | 欲望 70 | 高潮 {org_v} | 体力 80',
                ],
            }
            d = json.loads(sc.build_user_delta(
                ROOT, view, proj_e, [], [], act_txt, {'id': 'C', 'text': act_txt},
                None, None, {'before': 95, 'kind': 'action'}, {'clock': {'day': 3, 'time': '21:00'}, 'action_index': 2}, '',
                include_full_anchor=False, mode='dual_stream_v2', weekday='周三',
                director_roll={'triggered': False, 'scene_turns_in_place': 2},
            ))
            self.assertNotIn('body_lens_cue', d)
            il = d.get('intimate_lens_cue', '')
            self.assertIn(f'【亲密微距镜头·徐念薇·{label}】', il)
            self.assertIn('[N]/[A]直白写透部位形态', il)
            self.assertIn('[D:]守住徐念薇当下压抑失控骨相', il)
            # Non-release S4 turn MUST NEVER direct ejaculation
            self.assertNotIn('白浊精液', il)

        # 2. Attire compatibility in intimate_lens_cue: homewear never gets 黑丝/高跟; nude never gets strip commands
        st_hm = save_store.default_state()
        st_hm['intimate']['scene_active'] = True
        st_hm['intimate']['room_confirmed'] = True
        st_hm['intimate']['present_actors'] = ['沈知韫']
        st_hm['intimate']['attire']['沈知韫'] = {'outfit': 'default', 'state': 'neat', 'gifted_items': []}
        for t_i in range(1, 6):
            d_hm = json.loads(sc.build_user_delta(
                ROOT, {**st_hm, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': []},
                proj_e, [], [], '轻揉她的腰侧', {'id': 'B', 'text': '轻揉腰侧'},
                None, None, {'before': 95, 'kind': 'action'}, {'clock': {'day': t_i, 'time': '22:00'}, 'action_index': t_i}, '',
                include_full_anchor=False, mode='dual_stream_v2', weekday='周三',
                director_roll={'triggered': False, 'scene_turns_in_place': t_i},
            ))
            il_hm = d_hm.get('intimate_lens_cue', '')
            self.assertNotIn('超薄黑丝', il_hm)
            self.assertNotIn('细高跟', il_hm)

        st_nd = copy.deepcopy(st_hm)
        st_nd['intimate']['attire']['沈知韫'] = {'outfit': '', 'state': 'nude', 'gifted_items': []}
        for t_i in range(1, 6):
            d_nd = json.loads(sc.build_user_delta(
                ROOT, {**st_nd, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': []},
                proj_e, [], [], '贴近轻吻她', {'id': 'B', 'text': '轻吻'},
                None, None, {'before': 95, 'kind': 'action'}, {'clock': {'day': t_i, 'time': '22:30'}, 'action_index': t_i}, '',
                include_full_anchor=False, mode='dual_stream_v2', weekday='周三',
                director_roll={'triggered': False, 'scene_turns_in_place': t_i},
            ))
            il_nd = d_nd.get('intimate_lens_cue', '')
            self.assertNotIn('褪下或扯开', il_nd)
            self.assertNotIn('敞开衣襟', il_nd)
            self.assertNotIn('黑丝', il_nd)

        # 3. Edging / climax_held never emits ejaculation; explicit affirmative release DOES; post-release refractory & stamina<=15 suppress lens
        st_edge = copy.deepcopy(st_nd)
        st_edge['intimate']['climax_held_targets'] = ['沈知韫']
        for t_i in range(1, 5):
            d_ed = json.loads(sc.build_user_delta(
                ROOT, {**st_edge, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': ['[沈知韫] 好感 80 | 羞耻 40 | 堕落 30 | 欲望 85 | 高潮 99 | 体力 75']},
                proj_e, [], [], '吊着她寸止不许放', {'id': 'B', 'text': '寸止'},
                None, None, {'before': 95, 'kind': 'action'}, {'clock': {'day': t_i, 'time': '22:30'}, 'action_index': t_i}, '',
                include_full_anchor=False, mode='dual_stream_v2', weekday='周三',
                director_roll={'triggered': False, 'scene_turns_in_place': t_i},
            ))
            self.assertNotIn('白浊精液', d_ed.get('intimate_lens_cue', ''))

        st_rel = copy.deepcopy(st_nd)
        d_rel = json.loads(sc.build_user_delta(
            ROOT, {**st_rel, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': ['[沈知韫] 好感 80 | 羞耻 40 | 堕落 30 | 欲望 85 | 高潮 85 | 体力 75']},
            proj_e, [], [], '沉腰顶到底直接内射灌满她', {'id': 'C', 'text': '内射'},
            None, None, {'before': 95, 'kind': 'action'}, {'clock': {'day': 2, 'time': '22:30'}, 'action_index': 2}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周三',
        ))
        self.assertIn('白浊精液', d_rel.get('intimate_lens_cue', ''))

        st_after = copy.deepcopy(st_hm)
        st_after['intimate']['host_phys'].update({'session_releases': 1, 'refractory': 1})
        d_after = json.loads(sc.build_user_delta(
            ROOT, {**st_after, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': ['[沈知韫] 好感 80 | 羞耻 40 | 堕落 30 | 欲望 30 | 高潮 0 | 体力 70']},
            proj_e, [], [], '抱紧她轻轻安抚擦汗', {'id': 'A', 'text': '安抚'},
            None, None, {'before': 95, 'kind': 'action'}, {'clock': {'day': 2, 'time': '22:40'}, 'action_index': 3}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周三',
        ))
        self.assertNotIn('intimate_lens_cue', d_after)

        d_blackout = json.loads(sc.build_user_delta(
            ROOT, {**st_nd, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': ['[沈知韫] 好感 80 | 羞耻 40 | 堕落 30 | 欲望 80 | 高潮 80 | 体力 12']},
            proj_e, [], [], '继续抱紧她', {'id': 'B', 'text': '继续'},
            None, None, {'before': 95, 'kind': 'action'}, {'clock': {'day': 2, 'time': '22:45'}, 'action_index': 3}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周三',
        ))
        self.assertNotIn('intimate_lens_cue', d_blackout)

        # 4. Negation, stop, everyday verbs, remote spycam & malformed state guards
        for stop_txt in ('停手，先休息一下', '停止抽插'):
            d_stop = json.loads(sc.build_user_delta(
                ROOT, {**st_hm, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': []},
                proj_e, [], [], stop_txt, {'id': 'A', 'text': stop_txt},
                None, None, {'before': 95, 'kind': 'action'}, {'clock': {'day': 3, 'time': '22:00'}, 'action_index': 2}, '',
                include_full_anchor=False, mode='dual_stream_v2', weekday='周三',
            ))
            self.assertNotIn('intimate_lens_cue', d_stop, f'Failed stop suppression on: {stop_txt}')

        for s1_safe in ('感受到她心跳加速', '不要脱衣，只是抱着她', '先别抽插，安静贴着她', '带她进入卧室解开误会'):
            d_safe = json.loads(sc.build_user_delta(
                ROOT, {**st_hm, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': ['[沈知韫] 好感 70 | 羞耻 70 | 堕落 10 | 欲望 30 | 高潮 0 | 体力 90']},
                proj_e, [], [], s1_safe, {'id': 'A', 'text': s1_safe},
                None, None, {'before': 95, 'kind': 'action'}, {'clock': {'day': 3, 'time': '22:00'}, 'action_index': 2}, '',
                include_full_anchor=False, mode='dual_stream_v2', weekday='周三',
            ))
            self.assertIn('隔衣挑逗与边界撕裂', d_safe.get('intimate_lens_cue', ''), f'Misfired stage on: {s1_safe}')

        # Remote spycam suppresses intimate_lens_cue
        d_spy = json.loads(sc.build_user_delta(
            ROOT, {**st_hm, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': [], 'remote_vitals_targets': ['沈知韫']},
            proj_e, [], [], '查看暗镜画面', None, {'code': 'inspect_deployed'}, None,
            {'before': 95, 'kind': 'action'}, {'clock': {'day': 3, 'time': '22:00'}, 'action_index': 2}, '',
            include_full_anchor=False, mode='dual_stream_v2', weekday='周三',
        ))
        self.assertNotIn('intimate_lens_cue', d_spy)

        # Malformed state keys never crash helpers
        bad_st = {
            'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': [],
            'micro_states': {'沈知韫': 'bad'},
            'intimate': {'scene_active': True, 'room_confirmed': True, 'present_actors': ['沈知韫'], 'tipsy_turns': ['x'], 'attire': {'沈知韫': 'neat'}, 'wetness': ['x'], 'climax_held_targets': 1},
        }
        self.assertIsInstance(sc._has_daily_undertow_window(bad_st, '沈知韫', []), bool)
        self.assertIsInstance(sc._build_intimate_lens_cue(ROOT, bad_st, ['沈知韫'], '贴近她', None, [], heroines_here=['沈知韫'], scene_turns='bad', intimate_active=True, clock={'day': '第1天'}), str)

        # 5. single_prefix_v2 parity: no [N]/[A] or [D:] leak into JSON mode
        d_single = json.loads(sc.build_user_delta(
            ROOT, {**st_nd, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': ['[沈知韫] 好感 80 | 羞耻 40 | 堕落 30 | 欲望 85 | 高潮 50 | 体力 75']},
            proj_e, [], [], '贴近轻吻她', {'id': 'B', 'text': '轻吻'},
            None, None, {'before': 95, 'kind': 'action'}, {'clock': {'day': 2, 'time': '22:30'}, 'action_index': 2}, '',
            include_full_anchor=False, mode='single_prefix_v2', weekday='周三',
            output_contract={'format': 'json'},
        ))
        self.assertNotIn('[N]/[A]', d_single.get('intimate_lens_cue', ''))
        self.assertNotIn('[D:]', d_single.get('intimate_lens_cue', ''))
        self.assertIn('narration/action', d_single.get('intimate_lens_cue', ''))

        # 6. High-depravity vocal crack ONLY unlocks at dep>=45 + high arousal + low resentment/shame + aff>=45 + sta>15 + not stopped
        for h_vc in ('沈知韫', '苏婉青', '徐念薇'):
            for dep_v, des_v, org_v, res_v, sh_v, aff_v, sta_v, stop_v, expect_crack in (
                (44, 90, 50, 0, 40, 75, 80, False, False),
                (45, 79, 50, 0, 40, 75, 80, False, False),
                (45, 80, 50, 0, 40, 75, 80, False, True),
                (45, 50, 75, 0, 40, 75, 80, False, True),
                (50, 85, 50, 35, 40, 75, 80, False, False),  # high resentment blocked
                (50, 85, 50, 0, 65, 75, 80, False, False),   # high shame blocked
                (50, 85, 50, 0, 40, 40, 80, False, False),   # low aff blocked
                (50, 85, 50, 0, 40, 75, 12, False, False),   # blackout blocked
                (50, 85, 50, 0, 40, 75, 80, True, False),    # contact_stopped blocked
            ):
                st_v = save_store.default_state()
                st_v['contact_stopped'] = stop_v
                st_v['npc_mind'][h_vc]['resentment'] = res_v
                st_v['intimate']['scene_active'] = True
                st_v['intimate']['privacy'] = 'locked_private'
                st_v['intimate']['present_actors'] = [h_vc]
                view_v = {
                    **st_v,
                    'location': '徐家主宅',
                    'cast': [h_vc],
                    'panels': [
                        '[系统宿主] 体力 95 | 积分 50 | 经验值 0 | 魅力 75 | 商业嗅觉 40',
                        f'[{h_vc}] 好感 {aff_v} | 羞耻 {sh_v} | 堕落 {dep_v} | 欲望 {des_v} | 高潮 {org_v} | 体力 {sta_v}',
                    ],
                }
                brief_v = sc.compile_state_qualitative_brief(view_v, memory_text='')
                if expect_crack:
                    self.assertIn('【高堕落声轨裂口】', brief_v)
                    self.assertNotIn('[D:]', brief_v)
                else:
                    self.assertNotIn('【高堕落声轨裂口】', brief_v)

    def test_12_anti_euphemism_radar_and_zone2_somatic_directness(self):
        # 1. Anti-euphemism radar catches literary masking in intimate mode (>=1) and daily mode (>=2, including same phrase x2)
        h_mask_intl = [
            {'sequence': 1, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '滚烫的浪潮席卷全身，两人在欲海中灵魂交融。'}]},
            {'sequence': 2, 'messages': [{'kind': 'action', 'speaker': '苏婉青', 'text': '她喘息着贴紧你的胸口。'}]},
        ]
        hint_i = sc.analyze_recent_prose_rhythm(h_mask_intl, current_cast=['苏婉青'], intimate_active=True)
        self.assertIn('抽象文艺打码词', hint_i)
        self.assertIn('直接写出具体身体部位、受力形变', hint_i)
        # Suppressed when contact_stopped=True
        self.assertNotIn('抽象文艺打码词', sc.analyze_recent_prose_rhythm(h_mask_intl, current_cast=['苏婉青'], intimate_active=True, contact_stopped=True))
        # Protocol-neutral in single_prefix_v2
        hint_s = sc.analyze_recent_prose_rhythm(h_mask_intl, current_cast=['苏婉青'], intimate_active=True, is_single=True)
        self.assertIn('旁白与动作', hint_s)
        self.assertNotIn('[N]/[A]', hint_s)

        # Real 1-hit negative control in daily mode (1 match does NOT trigger daily >=2 threshold)
        h_mask_daily_one = [
            {'sequence': 1, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '她曼妙的身姿走过客厅。'}]},
            {'sequence': 2, 'messages': [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '文件放桌上吧。'}]},
        ]
        self.assertNotIn('抽象文艺打码词', sc.analyze_recent_prose_rhythm(h_mask_daily_one, current_cast=['沈知韫'], intimate_active=False))

        # Repeating the SAME euphemism twice across 2 daily turns MUST trigger daily radar
        h_mask_daily_same_x2 = [
            {'sequence': 1, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '衬衫勾勒出她曼妙的曲线。'}]},
            {'sequence': 2, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '灯光下曼妙的曲线格外显眼。'}]},
        ]
        hint_d2 = sc.analyze_recent_prose_rhythm(h_mask_daily_same_x2, current_cast=['苏婉青'], intimate_active=False)
        self.assertIn('抽象文艺打码词', hint_d2)
        self.assertIn('无契机干脆推进对话', hint_d2)

        # Dialogue/thought lines never trigger #15 narration euphemism radar
        h_mask_dlg_only = [
            {'sequence': 1, 'messages': [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '别扯什么灵魂交融和滚烫的浪潮。'}]},
            {'sequence': 2, 'messages': [{'kind': 'thought', 'speaker': '徐志北', 'text': '这气氛简直欲海翻腾。'}]},
        ]
        self.assertNotIn('抽象文艺打码词', sc.analyze_recent_prose_rhythm(h_mask_dlg_only, current_cast=['沈知韫'], intimate_active=True))

        # 2. Zone 2 somatic_lead, body_dev & host_phys are scrubbed of soft literary euphemisms, cross-heroine bleed, and 36D digits
        st_s = save_store.default_state()
        st_s['intimate']['scene_active'] = True
        st_s['intimate']['privacy'] = 'locked_private'
        st_s['intimate']['present_actors'] = ['苏婉青']
        st_s['intimate']['wetness']['苏婉青'] = 85
        st_s['intimate']['body_dev']['苏婉青']['core'] = 85
        st_s['intimate']['body_dev']['苏婉青']['chest'] = 85
        st_s['intimate']['host_phys'].update({'desire': 90, 'climax': 85, 'edging_streak': 2})
        view_s = {
            **st_s,
            'location': '市中心顶层公寓',
            'cast': ['苏婉青'],
            'panels': [
                '[系统宿主] 体力 95 | 积分 50 | 经验值 0 | 魅力 75 | 商业嗅觉 40',
                '[苏婉青] 好感 80 | 羞耻 45 | 堕落 40 | 欲望 85 | 高潮 85 | 体力 75 | 内射 6次',
            ],
        }
        brief_s = sc.compile_state_qualitative_brief(view_s, memory_text='', text='指尖探进她湿热小穴并揉捏胸口和手腕')
        for banned_euph in ('滚烫浪潮', '躯体深处潮湿充盈', '极敏渊薮', '腿心私密深处', '36D', '冷白指尖与腕骨'):
            self.assertNotIn(banned_euph, brief_s)
        self.assertIn('阴唇', brief_s)
        self.assertIn('小穴', brief_s)
        self.assertIn('肉棒', brief_s)
        self.assertNotIn('85', brief_s)

        # Clothed non-intimate sheer underwear at wet>=80 stays wearer-only (no visual translucency leak)
        st_sheer = save_store.default_state()
        st_sheer['intimate']['scene_active'] = False
        st_sheer['intimate']['present_actors'] = ['苏婉青']
        st_sheer['intimate']['wetness']['苏婉青'] = 85
        st_sheer['intimate']['wardrobe']['苏婉青']['owned'] = [{
            'id': 'W-SHEER', 'name': '薄纱底裤',
            'wardrobe': {'slot': 'panties', 'layer': 'under', 'concealable': True, 'boldness': 3, 'traits': ['sheer']},
        }]
        st_sheer['intimate']['wardrobe']['苏婉青']['equipped']['panties'] = 'W-SHEER'
        b_sheer = sc.compile_state_qualitative_brief({**st_sheer, 'location': '市中心顶层公寓', 'cast': ['苏婉青'], 'panels': ['[苏婉青] 好感 70 | 羞耻 60 | 堕落 10 | 欲望 60 | 体力 80']}, memory_text='')
        self.assertIn('仅当事人本人可感，外人不可见', b_sheer)
        self.assertNotIn('湿亮轮廓愈难遮掩', b_sheer)

        # 3. Static headroom holds strictly under dev-guardrails.md across all 3 styles, stage1/stage3, and Stage 2
        for style in ('natural', 'faithful', 'silent'):
            z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style=style)
            self.assertLess(len(z0), 8500)
        st3 = {'location': '徐家主宅', 'cast': ['沈知韫', '苏婉青', '徐念薇'], 'panels': [], 'intimate': {}, 'mechanics': {}}
        for stg in ('stage1', 'stage3'):
            z1_intl = sc.build_zone1_scene(
                ROOT, st3, st3['cast'], mode='dual_stream_v2', protagonist_style='natural',
                frozen_flags={'vig': False, 'intl': True, 'char_stage': {h: stg for h in st3['cast']}, 'unlocked_secrets': (), 'info_gap': False},
            )
            z1_vig_intl = sc.build_zone1_scene(
                ROOT, st3, st3['cast'], mode='dual_stream_v2', protagonist_style='natural',
                frozen_flags={'vig': True, 'intl': True, 'char_stage': {h: stg for h in st3['cast']}, 'unlocked_secrets': (), 'info_gap': False},
            )
            self.assertLess(len(z1_intl), 6400, f'Zone 1 ({stg} 3H+intl) exceeded 6400: {len(z1_intl)}')
            self.assertLess(len(z1_vig_intl), 7100, f'Zone 1 ({stg} 3H+vig+intl) exceeded 7100: {len(z1_vig_intl)}')


if __name__ == '__main__':
    unittest.main()
