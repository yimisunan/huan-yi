import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'scene_chat_dev/tests') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scene_chat_dev/tests'))

from test_interaction import fixture
import injection_core as ic
import interaction_runtime as ir
import round_runtime as rr
import save_store
import scene_cluster as scluster
import story_compiler as sc
import story_progression as sp
import voice_director as vd


def _make_facts(messages, cast, *, category='C', intimate=True, player_input=''):
    facts = ic.action_facts(messages, cast, player_input=player_input)
    sp._relation_facts(messages, cast, cast, facts)
    for r in facts:
        if r.get('kind') == 'touch' and r.get('result') == 'confirmed':
            r['eligible'] = ic.permitted_contact(r, category, intimate)
    return facts


def _run_resolution_e2e(
    messages,
    events,
    *,
    category='C',
    intimate=True,
    cluster_beat_count=1,
    privacy='locked_private',
    panel_overrides=None,
    scene_state=None,
    player_input='靠近她继续推进',
):
    import shutil
    with tempfile.TemporaryDirectory() as td:
        root = fixture(Path(td) / 'proj')
        cfg_dst = root / 'txt文件' / '互动运行配置.json'
        cfg_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / 'txt文件' / '互动运行配置.json', cfg_dst)
        st, mem_st, rec = save_store.load_bundle(root)
        st['location'] = '徐家主宅'
        st['cast'] = ['沈知韫']
        st['presence']['徐志北'] = '徐家主宅'
        st['presence']['沈知韫'] = '徐家主宅'
        st['intimate']['scene_active'] = bool(intimate)
        st['intimate']['privacy'] = privacy
        st['mechanics']['settlement_policy'] = 'v2'
        if panel_overrides:
            for who, vals in panel_overrides.items():
                st['panels'][who].update(vals)
        save_store.save_bundle(root, st, mem_st, rec)
        files = {rel: (root / rel).read_bytes() for rel in rr.FILES if (root / rel).is_file()}
        for extra in ('data.json', save_store.SAVE_STATE_PATH, save_store.MEMORY_LAYERS_PATH, save_store.RECENT_PLAYBACK_PATH):
            fp = root / extra
            if fp.is_file():
                files[extra] = fp.read_bytes()
        if isinstance(messages, str):
            msg_list = [{'kind': 'narration', 'speaker': '', 'text': messages}]
        else:
            msg_list = list(messages)
        quote_dict = {'kind': 'action', 'before': 100, 'reserved': 10, 'total': 10}
        if cluster_beat_count > 1:
            quote_dict.update({'cluster_seal': True, 'cluster_beat_count': cluster_beat_count, 'provisional_stamina_used': 10})
        body = {
            'messages': msg_list,
            'input': player_input,
            'present': ['徐志北', '沈知韫'],
            'cast': ['徐志北', '沈知韫'],
            'selection': {'option_id': 'custom', 'text': player_input},
            'audit': {'reservation': {'status': 'held', 'quote': quote_dict}},
            'cost_policy': {'category_policy': 'free', 'required_category': ''},
            'cluster_beat_count': cluster_beat_count,
            'resolution': {
                'category': category,
                'basis': '按正文实际互动与身体推进核定当前烈度',
                'clock': {'day': 1, 'time': '21:10', 'basis': '本段互动自然推进十分钟'},
                'events': list(events or []),
                'memory': {'fact': '', 'anchor_ops': [], 'chronicle_digest': ''},
                'conditions': {
                    'intensity': category,
                    'effective_progress': True,
                    'scene': '徐家主宅',
                    'npc': '沈知韫',
                    'action_changed': True,
                    'stress_signals': 0,
                    'breakout_triggered': [],
                },
                'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                'task': None,
                'items': [],
                **({'scene_state': scene_state} if scene_state is not None else {}),
            },
        }
        return sp.resolution(root, files, body)


class AttrSynergyOverhaulTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='attr_synergy_')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / '存档').mkdir(parents=True, exist_ok=True)
        self._orig_base = ic.BASE_DIR
        self._orig_mem = ic.MEMORY_FILE
        ic.BASE_DIR = str(self.root)
        ic.MEMORY_FILE = str(self.root / '存档/全局记忆库.txt')
        self.addCleanup(self._restore_mem)

    def _restore_mem(self):
        ic.BASE_DIR = self._orig_base
        ic.MEMORY_FILE = self._orig_mem

    def _save_state(self, st):
        save_store.save_bundle(self.root, st, save_store.default_memory_store())

    # ── P0-1: Narrow regex & rank > limit clamping instead of zero-wipeout ──

    def test_01_p01_rank_clamping_earlobe_lick_daily_b_sig_and_b_grade_light(self):
        # 1) Intimate B-tier kissing/licking earlobe stays rank=2 (NOT rank=3) and does NOT zero out tags
        prose_ear = '徐志北俯身贴近沈知韫耳畔，唇舌轻缓舔舐着她微烫的耳垂。'
        msgs = [{'kind': 'action', 'speaker': '徐志北', 'text': prose_ear}]
        facts = _make_facts(msgs, ['沈知韫'], category='B', intimate=True)
        touch_rows = [r for r in facts if r['kind'] == 'touch' and r['occurred']]
        self.assertTrue(touch_rows)
        self.assertEqual(touch_rows[0]['rank'], 2)
        admitted = sp._admit_tags(
            ic, ['C烈度_中度', '刺激_物理', '高潮_中度累积'], '沈知韫', prose_ear, facts, 'B', True,
        )
        self.assertEqual(set(admitted), {'C烈度_中度', '刺激_物理', '高潮_中度累积'})

        # 2) Intimate B-tier with rank=3 (chest sucking) clamps smoothly to limit=2 instead of wiping to []
        prose_chest = '徐志北低头吮吸沈知韫起伏的乳头，掌心托紧她微颤的腰侧。'
        msgs_c = [{'kind': 'action', 'speaker': '徐志北', 'text': prose_chest}]
        facts_c = _make_facts(msgs_c, ['沈知韫'], category='B', intimate=True)
        self.assertEqual(max(r['rank'] for r in facts_c if r['kind'] == 'touch'), 3)
        admitted_b = sp._admit_tags(
            ic, ['C烈度_深度', '刺激_物理', '高潮_重度累积'], '沈知韫', prose_chest, facts_c, 'B', True,
        )
        self.assertIn('C烈度_中度', admitted_b)
        self.assertIn('刺激_物理', admitted_b)
        self.assertIn('高潮_中度累积', admitted_b)

        # 3) Daily B-tier signature zone (沈知韫 foot) aligns with permitted_contact and admits DS_04 / DS_14
        prose_foot = '徐志北单膝半跪，掌心揉按着沈知韫微凉的脚踝与足弓。'
        msgs_f = [{'kind': 'action', 'speaker': '徐志北', 'text': prose_foot}]
        facts_f = _make_facts(msgs_f, ['沈知韫'], category='B', intimate=False)
        self.assertTrue(any(r.get('eligible') and r.get('zone') == 'foot' for r in facts_f))
        admitted_f = sp._admit_tags(ic, ['刺激_物理', '高潮_轻度累积'], '沈知韫', prose_foot, facts_f, 'B', False)
        self.assertIn('刺激_物理', admitted_f)
        self.assertIn('高潮_轻度累积', admitted_f)

        # 4) Non-touch intimate tease admits C烈度_轻度, and _weaken_b_grade_c keeps C烈度_轻度 instead of dropping
        prose_tease = '徐志北压低声音凑近她耳侧调侃，沈知韫呼吸一乱、耳根瞬间泛红。'
        facts_t = _make_facts([{'kind': 'narration', 'speaker': '', 'text': prose_tease}], ['沈知韫'], category='A', intimate=True)
        grades = {}
        admitted_t = sp._admit_tags(ic, ['C烈度_轻度'], '沈知韫', prose_tease, facts_t, 'A', True, grade_out=grades)
        self.assertEqual(admitted_t, ['C烈度_轻度'])
        weak_notes = []
        kept_light = sp._weaken_b_grade_c(ic, ['C烈度_轻度'], {'C烈度_轻度': 'B'}, '沈知韫', weak_notes)
        self.assertEqual(kept_light, ['C烈度_轻度'])

        # 5) Everyday hand-retract / brief breath separation does NOT trigger _STOP, while explicit stop STILL blocks
        prose_hair = '沈知韫收回手理了理鬓边散落的长发，随后徐志北轻轻吻住她的唇瓣。'
        facts_h = ic.action_facts([{'kind': 'narration', 'speaker': '', 'text': prose_hair}], ['沈知韫'])
        self.assertFalse(any(r['kind'] == 'stop' for r in facts_h))
        self.assertTrue(any(r['kind'] == 'touch' and r['result'] == 'confirmed' for r in facts_h))

        prose_stop = '沈知韫猛地喊停别碰我，徐志北随后又伸手去摸她的腰侧。'
        facts_s = ic.action_facts([{'kind': 'narration', 'speaker': '', 'text': prose_stop}], ['沈知韫'])
        self.assertTrue(any(r['kind'] == 'stop' and r.get('boundary') for r in facts_s))
        self.assertTrue(any(r['kind'] == 'touch' and r['result'] == 'blocked' for r in facts_s))

    # ── P0-2: Lock-break per-clause question check, natural initiative, near-lock window & non-zero downgrade ──

    def test_02_p02_lock_break_synergy_and_no_silent_drop(self):
        tag30 = ic._event_tag('DEPRAVITY_04')
        # 1) Compound dialogue with leading question + active crossing clause generates request
        dlg_pos = '门反锁好了吗？锁好了就过来吻我，今晚我不想忍了。'
        msgs_pos = [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': dlg_pos}]
        facts_pos = _make_facts(msgs_pos, ['沈知韫'], category='B', intimate=False)
        self.assertTrue(any(r['kind'] == 'request' and r['heroine'] == '沈知韫' for r in facts_pos))
        self.assertEqual(sp._admit_tags(ic, [tag30], '沈知韫', dlg_pos, facts_pos, 'B', False), [tag30])

        # Pure rhetorical question (with or without 吗) STILL blocked
        for dlg_q in ('难道你想让我现在过来吻你吗？', '你现在就要过来吻我？'):
            facts_q = _make_facts([{'kind': 'dialogue', 'speaker': '沈知韫', 'text': dlg_q}], ['沈知韫'], category='C', intimate=True)
            self.assertEqual(sp._admit_tags(ic, [tag30], '沈知韫', dlg_q, facts_q, 'C', True), [], dlg_q)

        # 2) Natural active crossing action (locking door + unfastening dress strap) generates reciprocal initiative
        act_cross = '沈知韫反手锁上门，缓缓褪下真丝睡裙肩带贴进徐志北怀里。'
        facts_ac = _make_facts([{'kind': 'action', 'speaker': '沈知韫', 'text': act_cross}], ['沈知韫'], category='B', intimate=False)
        self.assertEqual(sp._admit_tags(ic, [tag30], '沈知韫', act_cross, facts_ac, 'B', False), [tag30])

        # 3) Private B-tier at dep=24 with DEPRAVITY_08 (+3) + DEPRAVITY_04 (+5) = 32 >= 30 passes _gate_relations
        st = save_store.default_state()
        st['panels']['沈知韫']['堕落'] = 24
        st['intimate']['privacy'] = 'locked_private'
        grp_ok = {'affection_events': {}, 'depravity_events': {'沈知韫': ['堕落_防线失守', tag30]}, 'shame_events': {}, 'ds_events': {}}
        sp._gate_relations(ic, grp_ok, facts_ac, st, 'B', False, [])
        self.assertIn(tag30, grp_ok['depravity_events'].get('沈知韫', []))

        # 4) Far from cap (dep=18, cap=30): smooth downgrade to DEPRAVITY_08 (+3) + note instead of wiping progress
        st_far = copy.deepcopy(st)
        st_far['panels']['沈知韫']['堕落'] = 18
        notes_far = []
        grp_far = {'affection_events': {}, 'depravity_events': {'沈知韫': [tag30]}, 'shame_events': {}, 'ds_events': {}}
        sp._gate_relations(ic, grp_far, facts_ac, st_far, 'C', True, notes_far)
        self.assertNotIn(tag30, grp_far['depravity_events'].get('沈知韫', []))
        self.assertIn('堕落_防线失守', grp_far['depravity_events'].get('沈知韫', []))
        self.assertTrue(any('折算为' in n['text'] for n in notes_far))

    # ── P0-3: Budget order keeps creampie & fact-recovered DS_17 + fair ds_events retention ──

    def test_03_p03_budget_order_preserves_creampie_and_ds17(self):
        prose = '徐志北褪去沈知韫衣物深吻揉抚她敏感处，随即狠操抽插直抵深处，她失控高潮痉挛泄身，他将滚烫浊液尽数射进她深处内射。'
        events = [
            {'group': 'shame_events', 'target': '沈知韫', 'tags': ['C烈度_深度', 'C烈度_重度', '内射_首次核爆'], 'evidence': prose},
            {'group': 'affection_events', 'target': '沈知韫', 'tags': ['情感共振_深度交心', '危机并肩_实质破局'], 'evidence': prose},
            {'group': 'depravity_events', 'target': '沈知韫', 'tags': ['堕落_防线失守', '堕落_绝顶蚀刻'], 'evidence': prose},
            {'group': 'ds_events', 'target': '沈知韫', 'tags': ['刺激_物理', '高潮_重度累积'], 'evidence': prose},
        ]
        out = _run_resolution_e2e(prose, events, category='C', intimate=True)
        sh_tags = out['events']['shame_events'].get('沈知韫', [])
        ds_tags = out['events']['ds_events'].get('沈知韫', [])
        self.assertIn('内射_常规', sh_tags)
        self.assertIn('C烈度_重度', sh_tags)
        self.assertNotIn('C烈度_深度', sh_tags)
        self.assertIn('触发高潮_绝顶清算', ds_tags)
        self.assertIn('刺激_物理', ds_tags)

    # ── P0-4: Cluster shadow physiology desire/acute_shame + seal intimate_mode & beat_steps shame scaling ──

    def test_04_p04_cluster_shadow_desire_acute_shame_and_seal_scaling(self):
        st = save_store.default_state()
        st['location'] = '徐家主宅'
        st['cast'] = ['沈知韫']
        st['presence']['徐志北']['location'] = '徐家主宅'
        st['presence']['沈知韫']['location'] = '徐家主宅'
        st['intimate']['privacy'] = 'semi_open'
        st['panels']['沈知韫']['欲望'] = 15
        cl = {
            'location': '徐家主宅',
            'cast': ['沈知韫'],
            'beats': [
                {'input': '贴近亲吻她并揉抚胸部', 'messages': [{'kind': 'action', 'speaker': '徐志北', 'text': '徐志北扣住沈知韫后颈深吻，掌心隔衣揉捏她起伏的双乳。'}]},
                {'input': '继续深入抽插', 'messages': [{'kind': 'action', 'speaker': '徐志北', 'text': '徐志北缓缓挺入沈知韫湿热花穴深处抽插顶弄。'}]},
            ],
        }
        sh = scluster.compute_shadow_physiology(st, cl)
        self.assertTrue(sh['estimated'])
        self.assertTrue(sh['scene_active'])
        self.assertGreater(sh['desire']['沈知韫'], 15)
        self.assertGreater(sh['acute_shame']['沈知韫'], 0)
        overlaid = scluster.apply_shadow_physiology_to_state(st, sh)
        self.assertEqual(overlaid['panels']['沈知韫']['欲望'], sh['desire']['沈知韫'])
        self.assertEqual(overlaid['intimate']['acute_shame']['沈知韫'], sh['acute_shame']['沈知韫'])
        # Original input state untouched
        self.assertEqual(st['panels']['沈知韫']['欲望'], 15)

        # Daily -> intimate cluster seal with pre-cluster scene_active=False must NOT fail _round_conditions on B-tier C烈度_中度
        prose_cl = '两人从寒暄逐渐贴近，徐志北扣住沈知韫纤腰深吻她的唇瓣并轻揉锁骨。'
        out_cl = _run_resolution_e2e(
            prose_cl,
            [{'group': 'shame_events', 'target': '沈知韫', 'tags': ['C烈度_中度'], 'evidence': prose_cl}],
            category='B',
            intimate=False,
            cluster_beat_count=2,
            scene_state={'intimate_active': True},
        )
        self.assertIn('C烈度_中度', out_cl['events']['shame_events'].get('沈知韫', []))

        # Multi-beat shame soft cap scales cleanly with beat_steps (1 beat stays -7, 3 beats scales wider)
        st_sh = save_store.default_state()
        st_sh['panels']['沈知韫'].update({'羞耻': 85, '堕落': 65, '被动': 2})
        self._save_state(st_sh)
        s1 = ic.process_shame_system({'沈知韫': ['C烈度_重度', '首次']}, ic.MEMORY_FILE, privacy='thin_wall', host_charm=95, beat_steps=1)['沈知韫']
        s3 = ic.process_shame_system({'沈知韫': ['C烈度_重度', '首次']}, ic.MEMORY_FILE, privacy='thin_wall', host_charm=95, beat_steps=3)['沈知韫']
        self.assertEqual(85 - s1, 7)
        self.assertGreater(85 - s3, 7)
        self.assertLessEqual(85 - s3, 12)

    # ── P1-1 ~ P1-5: Breakthrough order, micro/phone defense, SHAME_19 subtext, pacing & context ──

    def test_05_p11_to_p14_pipeline_defense_shame19_and_natural_peak(self):
        # P1-1: Unverified DS_07 (desire=30 < bt_floor=70) must NOT prematurely deduct extra -2 shame in apply_story_events
        st = save_store.default_state()
        st['panels']['沈知韫'].update({'羞耻': 65, '堕落': 10, '欲望': 30})
        st['intimate']['scene_active'] = True
        self._save_state(copy.deepcopy(st))
        ic.apply_story_events(
            {'shame_events': {'沈知韫': ['C烈度_中度']}, 'ds_events': {'沈知韫': ['刺激_物理']}},
            None, 1, active_cast=['沈知韫'], action_category='C',
        )
        st_plain, _, _ = save_store.load_bundle(self.root)
        self.assertLess(st_plain['panels']['沈知韫']['羞耻'], 65)
        self._save_state(copy.deepcopy(st))
        r_fake_bt = ic.apply_story_events(
            {'shame_events': {'沈知韫': ['C烈度_中度']}, 'ds_events': {'沈知韫': ['刺激_物理', '临界突破_心理羞辱']}},
            None, 1, active_cast=['沈知韫'], action_category='C',
        )
        st_fake_bt, _, _ = save_store.load_bundle(self.root)
        self.assertEqual(st_fake_bt['panels']['沈知韫']['羞耻'], st_plain['panels']['沈知韫']['羞耻'])
        self.assertTrue(any('尚未触及临界突破门槛' in n['text'] for n in r_fake_bt['calc_notes']))

        # P1-2: Single-source defense evaluation recognizes high depravity even at passive Lv.0
        st_def = save_store.default_state()
        st_def['panels']['苏婉青'].update({'堕落': 55, '羞耻': 50, '好感': 85, '被动': 0})
        d_res = ic.evaluate_heroine_defense_state(st_def, '苏婉青')
        self.assertFalse(d_res['defense_intact'])
        self.assertEqual(d_res['tier'], 'broken')
        st_def['npc_mind']['苏婉青']['resentment'] = 35
        self.assertTrue(ic.evaluate_heroine_defense_state(st_def, '苏婉青')['defense_intact'])

        # P1-3: SHAME_19 admits visible dialogue containing ｛surface｜subtext｝ while still blocking pure [T:] thought
        dlg_sub = '｛别这么看我，像什么话｜耳根发烫心跳一乱，却没真的移开目光｝'
        out_sub = _run_resolution_e2e(
            [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': dlg_sub}],
            [{'group': 'shame_events', 'target': '沈知韫', 'tags': ['心理破冰_暧昧试探'], 'evidence': dlg_sub}],
            category='A', intimate=False,
        )
        self.assertIn('心理破冰_暧昧试探', out_sub['events']['shame_events'].get('沈知韫', []))

        t_only = '耳根发烫，心跳漏拍，心里暗自羞窘。'
        out_thought = _run_resolution_e2e(
            [{'kind': 'narration', 'speaker': '', 'text': '沈知韫安静地坐在桌前。'},
             {'kind': 'thought', 'speaker': '沈知韫', 'text': t_only}],
            [{'group': 'shame_events', 'target': '沈知韫', 'tags': ['心理破冰_暧昧试探'], 'evidence': t_only}],
            category='A', intimate=False,
        )
        self.assertNotIn('心理破冰_暧昧试探', out_thought['events']['shame_events'].get('沈知韫', []))

        # P1-4: Homogenization applies BEFORE soft cap; SHAME_14 merges with co-occurring events; natural peak-to-100
        st_hom = save_store.default_state()
        st_hom['panels']['沈知韫'].update({'羞耻': 85, '堕落': 10, '被动': 2})
        self._save_state(st_hom)
        # Base heavy first (-6) + charm95(-1) + sig_zone(-1) + inter_heroine(-1) -> -9 * thin_wall 1.25 = -11;
        # imm2 x0.7 = -8 -> soft cap -7 => 78 (old order: soft cap -7 first -> x0.7 = -5 => 80)
        sh_hom = ic.process_shame_system(
            {'沈知韫': ['C烈度_重度', '首次', '同质化免疫_回合2']},
            ic.MEMORY_FILE, privacy='thin_wall', host_charm=95,
            body_acts={'沈知韫': ['foot']}, inter_heroine_active=True,
        )['沈知韫']
        self.assertEqual(sh_hom, 78)

        # SHAME_14 co-occurring with SHAME_09 merges instead of wiping SHAME_09
        st_reb = save_store.default_state()
        st_reb['panels']['沈知韫'].update({'羞耻': 40, '堕落': 20})
        self._save_state(st_reb)
        sh_reb_only = ic.process_shame_system({'沈知韫': ['耻感反弹_苏醒']}, ic.MEMORY_FILE)['沈知韫']
        sh_reb_combo = ic.process_shame_system({'沈知韫': ['耻感反弹_苏醒', '无意识被侵_苏醒发现']}, ic.MEMORY_FILE)['沈知韫']
        self.assertLess(sh_reb_combo, sh_reb_only)

        # Natural peak-to-100 without DS_06/DS_07 when deep/heavy intimate + high wetness + high affection
        st_np = save_store.default_state()
        st_np['mechanics']['depravity_unlocked_caps']['苏婉青'] = 60
        st_np['panels']['苏婉青'].update({'欲望': 90, '好感': 75, '堕落': 50, '羞耻': 35, '体力': 80, '高潮': 50})
        self._save_state(st_np)
        ds_np = ic.process_desire_stamina_system(
            {'苏婉青': ['刺激_物理']},
            ic.MEMORY_FILE,
            shame_events={'苏婉青': ['C烈度_重度']},
            body_acts={'苏婉青': ['core']},
            wetness_map={'苏婉青': 85},
            session_orgasms_map={'苏婉青': 1},
            intimate_active=True,
        )['苏婉青']
        self.assertEqual(ds_np['欲望'], 100)

        # Flirt SHAME_19 prevents non-intimate cooling and allows seepage ONLY when SHAME_19 actually fires
        st_fl = save_store.default_state()
        st_fl['mechanics']['depravity_unlocked_caps']['苏婉青'] = 90
        st_fl['panels']['苏婉青'].update({'欲望': 20, '好感': 80, '堕落': 65, '羞耻': 60, '被动': 2, '体力': 80})
        self._save_state(st_fl)
        ds_fl = ic.process_desire_stamina_system(
            {},
            ic.MEMORY_FILE,
            active_cast=['苏婉青'],
            shame_events={'苏婉青': ['心理破冰_暧昧试探']},
            allow_natural_cooling=True,
            intimate_active=False,
            privacy='locked_private',
        )['苏婉青']
        self.assertGreaterEqual(ds_fl['欲望'], 22)

        # Blocked SHAME_19 (low shame 35 <= Lv.0 floor 70) must NOT prevent cooling or grant flirt seepage
        st_fl_blk = save_store.default_state()
        st_fl_blk['panels']['苏婉青'].update({'欲望': 40, '好感': 80, '堕落': 40, '羞耻': 35, '被动': 0, '体力': 80})
        self._save_state(st_fl_blk)
        ds_fl_blk = ic.process_desire_stamina_system(
            {},
            ic.MEMORY_FILE,
            active_cast=['苏婉青'],
            shame_events={'苏婉青': ['心理破冰_暧昧试探']},
            allow_natural_cooling=True,
            intimate_active=False,
            privacy='locked_private',
        )['苏婉青']
        self.assertLess(ds_fl_blk['欲望'], 40)

    # ── P1-5, P2-1, P2-2: 3+ room pinned flags, constants alignment & frontend contracts ──

    def test_06_p15_p2_pinned_flags_constants_and_frontend_contracts(self):
        # P1-5: 3-heroine room retains near-lock & climax-exhaustion anchors (not truncated out)
        st3 = save_store.default_state()
        st3['location'] = '徐家主宅'
        st3['cast'] = ['沈知韫', '苏婉青', '徐念薇']
        for h in save_store.HEROINES:
            st3['presence'][h]['location'] = '徐家主宅'
        st3['intimate']['scene_active'] = True
        st3['intimate']['privacy'] = 'locked_private'
        st3['intimate']['present_actors'] = ['沈知韫', '苏婉青', '徐念薇']
        st3['intimate']['afterglow_window']['沈知韫'] = {'turns': 2, 'orgasm_count': 1, 'fluid_relief_grace': True, 'aftercare_extended': False}
        st3['intimate']['wetness']['沈知韫'] = 85
        st3['panels']['沈知韫'].update({'堕落': 24, '羞耻': 35, '欲望': 88, '体力': 12, '高潮': 85, '好感': 75})
        brief = sc.compile_state_qualitative_brief(st3, '', root=ROOT)
        self.assertIn('已逼近阶段上限', brief)
        self.assertIn('高潮余韵脱力', brief)

        # P2-1: task_caps default 30 & shop grade unlock alignment & shared constants
        spec = sc.build_settlement_spec(
            ROOT, save_store.default_state(), {'text': '', 'sources': []}, 'test', None, None, '',
            {'kind': 'action'}, {'memory_round': 1}, '', {'kind': 'action'}, {}, {},
        )
        tc = spec['user_context']['task_caps']
        self.assertEqual(tc['沈知韫_堕落_max'], 30)
        self.assertEqual(tc['苏婉青_堕落_max'], 30)
        self.assertEqual(tc['徐念薇_堕落_max'], 30)
        self.assertEqual(sp._default_unlock_req_for_grade('T3', 'intimate', 'consumable_target')['min_biz'], 24)
        self.assertEqual(sp._default_unlock_req_for_grade('T4', 'intimate', 'consumable_target')['min_biz'], 45)
        self.assertEqual(save_store.ACUTE_SHAME_ACTIVE, 45)
        self.assertEqual(vd._VD_ACUTE_SHAME_ACTIVE, 45)

        # P1-5: hot-session body_context_v2 reads fresh_z1_flags['intl'] / scene_active instead of frozen zone1_flags['intl']
        ir_src = (ROOT / 'interaction_runtime.py').read_text(encoding='utf-8')
        self.assertIn("fresh_z1_flags['intl']", ir_src)
        self.assertNotIn("and (zone1_flags['intl'] or bool(re.search('手腕", ir_src)

        # P2-2: Frontend JS contracts
        js = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        self.assertIn("useDesire ? '欲望' : '堕落'", js)
        self.assertNotIn("useDesire ? '欲望' : '沉沦'", js)
        self.assertIn('反差羞潮', js)
        self.assertIn('const depShade = node(\'i\', \'stat-cap-shade\')', js)
        self.assertIn('s.passiveLv >= 2 ? 55 : 70', js)
        self.assertIn('堕落阶梯破锁', js)

    # ── Independent adversarial boundary regressions (all 17 findings) ──

    def test_07_adversarial_boundary_regressions(self):
        # 1) Forceful push with look-at MUST still trigger _STOP (no everyday bypass)
        for bad_push in ('沈知韫一把推开徐志北看他。', '沈知韫用力推开半寸喘口气。', '沈知韫推开徐志北喘口气。'):
            fs_push = ic.action_facts([{'kind': 'narration', 'speaker': '', 'text': bad_push}], ['沈知韫'])
            self.assertTrue(any(r['kind'] == 'stop' for r in fs_push), bad_push)
        ok_push = '沈知韫轻推开半寸喘口气，随后徐志北又吻住她的唇瓣。'
        fs_ok = ic.action_facts([{'kind': 'narration', 'speaker': '', 'text': ok_push}], ['沈知韫'])
        self.assertFalse(any(r['kind'] == 'stop' for r in fs_ok))

        # 2) _HEROINE_ACTIVE_CROSS_RE: solo mundane dressing, third-party male, host-initiated, explicit oral kiss
        solo_shirt = '沈知韫觉得屋里闷热，抬手解开了衬衫最上面的纽扣。'
        self.assertEqual(list(ic._contact_details(solo_shirt, '沈知韫', ['沈知韫'])), [])

        xcy_hug = '沈知韫走到徐承邺面前，主动环住他的脖颈。'
        self.assertEqual(list(ic._contact_details(xcy_hug, '沈知韫', ['沈知韫'])), [])

        host_lift = '沈知韫站在桌边时徐志北径直掀开裙摆。'
        self.assertFalse(any(d[4] == 'reciprocal' for d in ic._contact_details(host_lift, '', ['沈知韫'])))

        kiss_active = '沈知韫扑进徐志北怀里主动深吻他的嘴唇。'
        det_kiss = list(ic._contact_details(kiss_active, '沈知韫', ['沈知韫']))
        self.assertTrue(any(d[3] == 'oral' and d[4] == 'reciprocal' for d in det_kiss))

        # 3) _relation_facts request: mundane / negated / ！？ must NOT forge request
        for bad_dlg in (
            '进来吧。',
            '由我来安排明天的董事会吧。',
            '我实在忍不住了，先去趟洗手间。',
            '我才不是想要你！',
            '别进来吧！',
            '请别抱紧我！',
            '难道你要我吻你！？',
        ):
            f_bad = _make_facts([{'kind': 'dialogue', 'speaker': '沈知韫', 'text': bad_dlg}], ['沈知韫'])
            self.assertFalse(any(r['kind'] == 'request' for r in f_bad), bad_dlg)

        # 4) C烈度_轻度 blocks [T:] thought, interrupted=True, hostile '离我远点', and cross-heroine quotes
        t_only_c = '耳根发烫，呼吸一乱，心底暗自羞窘。'
        out_tc = _run_resolution_e2e(
            [{'kind': 'narration', 'speaker': '', 'text': '沈知韫安静端坐。'},
             {'kind': 'thought', 'speaker': '沈知韫', 'text': t_only_c}],
            [{'group': 'shame_events', 'target': '沈知韫', 'tags': ['C烈度_轻度'], 'evidence': t_only_c}],
            category='A', intimate=True,
        )
        self.assertNotIn('C烈度_轻度', out_tc['events']['shame_events'].get('沈知韫', []))

        prose_tease = '徐志北凑近耳侧调侃，沈知韫耳根泛红。'
        self.assertEqual(
            sp._admit_tags(ic, ['C烈度_轻度'], '沈知韫', prose_tease, [], 'A', True, interrupted=True),
            [],
        )
        self.assertEqual(
            sp._admit_tags(ic, ['心理破冰_暧昧试探'], '沈知韫', '沈知韫冷着脸说离我远点，指节发白。', [], 'A', False),
            [],
        )
        cross_q = '苏婉青耳尖泛红，呼吸微乱。'
        self.assertEqual(
            sp._admit_tags(
                ic, ['心理破冰_暧昧试探', 'C烈度_轻度'], '沈知韫', cross_q, [], 'A', True,
                messages=[{'kind': 'narration', 'speaker': '', 'text': cross_q}],
            ),
            [],
        )

        # 5) Non-intimate DS_04 & HOST_02 block rank > max(1, ds_limit) (daily B non-sig rank=3 & daily A HOST_02)
        prose_chest = '徐志北低头吮吸沈知韫起伏的乳头。'
        f_chest = _make_facts([{'kind': 'action', 'speaker': '徐志北', 'text': prose_chest}], ['沈知韫'], category='B', intimate=False)
        self.assertEqual(sp._admit_tags(ic, ['刺激_物理'], '沈知韫', prose_chest, f_chest, 'B', False), [])
        self.assertEqual(sp._admit_tags(ic, [ic._event_tag('HOST_02')], '系统宿主', prose_chest, f_chest, 'A', False), [])

        # 6) Cluster seal intimate_mode does NOT promote on open_public A-tier hand-holding
        prose_hand = '徐志北在客厅顺手牵起沈知韫的手。'
        out_pub_cl = _run_resolution_e2e(
            prose_hand,
            [{'group': 'shame_events', 'target': '沈知韫', 'tags': ['C烈度_中度'], 'evidence': prose_hand}],
            category='A', intimate=False, cluster_beat_count=2, privacy='open_public',
            scene_state={'intimate_active': True, 'privacy': 'open_public'},
        )
        self.assertNotIn('C烈度_中度', out_pub_cl['events']['shame_events'].get('沈知韫', []))

        # 7) Daily B locked_private far-from-cap DEPRAVITY_04 must NOT inject DEPRAVITY_08 outside C/intimate
        tag30 = ic._event_tag('DEPRAVITY_04')
        act_cross = '沈知韫反手锁上门，缓缓褪下真丝睡裙肩带贴进徐志北怀里。'
        facts_ac = _make_facts([{'kind': 'action', 'speaker': '沈知韫', 'text': act_cross}], ['沈知韫'], category='B', intimate=False)
        st_b_far = save_store.default_state()
        st_b_far['panels']['沈知韫']['堕落'] = 10
        st_b_far['intimate']['privacy'] = 'locked_private'
        grp_b_far = {'affection_events': {}, 'depravity_events': {'沈知韫': [tag30]}, 'shame_events': {}, 'ds_events': {}}
        sp._gate_relations(ic, grp_b_far, facts_ac, st_b_far, 'B', False, [])
        self.assertEqual(grp_b_far['depravity_events'].get('沈知韫', []), [])

        # 8) Post-desire shame softening respects shame_soft_cap (-7 when shame>70) even when breakthrough succeeds
        st_cap = save_store.default_state()
        st_cap['panels']['系统宿主']['魅力'] = 95
        st_cap['panels']['沈知韫'].update({'羞耻': 85, '堕落': 10, '欲望': 62, '被动': 2, '体力': 90, '好感': 80})
        st_cap['intimate']['scene_active'] = True
        st_cap['intimate']['privacy'] = 'thin_wall'
        self._save_state(st_cap)
        ic.apply_story_events(
            {
                'shame_events': {'沈知韫': ['C烈度_重度', '首次']},
                'ds_events': {'沈知韫': ['刺激_物理', ic._event_tag('DS_06')]},
            },
            None, 1, active_cast=['沈知韫'],
            body_acts={'沈知韫': ['foot']}, action_category='C',
        )
        st_after_cap, _, _ = save_store.load_bundle(self.root)
        self.assertEqual(st_after_cap['panels']['沈知韫']['欲望'], 100)
        self.assertEqual(st_after_cap['panels']['沈知韫']['羞耻'], 78)  # 85 - 7 soft cap, never 76

        # 9) evaluate_heroine_defense_state fails closed on empty/None/malformed state & parses formatted strings
        self.assertTrue(ic.evaluate_heroine_defense_state({}, '沈知韫')['defense_intact'])
        self.assertTrue(ic.evaluate_heroine_defense_state({'panels': {'沈知韫': {'羞耻': None}}}, '沈知韫')['defense_intact'])
        self.assertTrue(ic.evaluate_heroine_defense_state({'panels': {'沈知韫': {'羞耻': '85/100', '被动': 'Lv.1'}}, 'npc_mind': None}, '沈知韫')['defense_intact'])

        # 10) apply_shadow_physiology_to_state survives None/non-numeric & preview desire caps at 80 before high wetness
        st_sh_safe = save_store.default_state()
        ov_safe = scluster.apply_shadow_physiology_to_state(
            st_sh_safe,
            {'estimated': True, 'desire': {'沈知韫': None, '苏婉青': 'bad'}, 'acute_shame': {'沈知韫': None}, 'wetness': {'沈知韫': 30}},
        )
        self.assertEqual(ov_safe['intimate']['wetness']['沈知韫'], 30)
        self.assertEqual(ov_safe['panels']['沈知韫']['欲望'], 0)

        # 11) _cap_turn_tags keeps supporting DEPRAVITY_08 alongside DEPRAVITY_04 even under 8-tag budget
        grp_cap = {
            'shame_events': {'沈知韫': ['C烈度_重度', '内射_常规']},
            'affection_events': {'沈知韫': ['情感共振_深度交心', '危机并肩_实质破局']},
            'depravity_events': {'沈知韫': ['堕落_防线失守', '堕落_暗中共谋', tag30]},
            'ds_events': {'沈知韫': ['刺激_物理', '高潮_重度累积', '触发高潮_绝顶清算']},
        }
        sp._cap_turn_tags(ic, grp_cap, {}, [], limit=6)
        self.assertIn(tag30, grp_cap['depravity_events']['沈知韫'])
        self.assertIn('堕落_防线失守', grp_cap['depravity_events']['沈知韫'])

        # 12) collect_state_deltas includes target on depravity_unlock & frontend JS checks target + → + scope
        sb_d = save_store.default_state()
        sa_d = copy.deepcopy(sb_d)
        sa_d['mechanics']['depravity_unlocked_caps']['苏婉青'] = 60
        _, notes_d = sp.collect_state_deltas(sb_d, sa_d)
        du_notes = [n for n in notes_d if isinstance(n, dict) and n.get('kind') == 'depravity_unlock']
        self.assertEqual(len(du_notes), 1)
        self.assertEqual(du_notes[0].get('target'), '苏婉青')

        js = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        self.assertIn("cn.scope !== 'depravity'", js)
        self.assertIn("/(?:解封至|→)\\s*(60|90|100)/", js)
        self.assertIn('const isFiniteNum = v =>', js)
        self.assertLess(js.index('const ATTR_TIERS ='), js.index('function resolveCharacterAsset('))


if __name__ == '__main__':
    unittest.main(verbosity=2)
