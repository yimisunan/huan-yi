#!/usr/bin/env python3
"""羞耻属性全链路改造（P0 + P1 + P2）专项回归与边界测试。"""
import copy
import json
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
import story_compiler as sc
import story_progression as sp
import voice_director as vd


def _make_facts(messages, cast, *, category='A', intimate=False, privacy='semi_open'):
    facts = ic.action_facts(messages, list(cast))
    sp._relation_facts(messages, list(cast), list(cast), facts)
    for row in facts:
        if row.get('kind') == 'touch' and row.get('result') == 'confirmed':
            row['eligible'] = ic.permitted_contact(row, category, intimate)
    return facts


def _run_resolution_e2e(prose, raw_events, *, category='A', privacy='semi_open',
                        intimate=False, policy='v2', cluster_beat_count=1):
    import shutil
    with tempfile.TemporaryDirectory() as td:
        root = fixture(Path(td) / 'proj')
        cfg_dst = root / 'txt文件' / '互动运行配置.json'
        cfg_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / 'txt文件' / '互动运行配置.json', cfg_dst)
        st, mem_st, rec = save_store.load_bundle(root)
        st['intimate']['privacy'] = privacy
        st['intimate']['scene_active'] = intimate
        st['mechanics']['settlement_policy'] = policy
        st['presence']['徐志北'] = '徐家主宅'
        st['cast'] = ['沈知韫', '苏婉青', '徐念薇', '徐承邺']
        for p in ('沈知韫', '苏婉青', '徐念薇', '徐承邺'):
            st['presence'][p] = '徐家主宅'
        save_store.save_bundle(root, st, mem_st, rec)
        files = {rel: (root / rel).read_bytes() for rel in rr.FILES if (root / rel).is_file()}
        for extra in ('data.json', save_store.SAVE_STATE_PATH, save_store.MEMORY_LAYERS_PATH, save_store.RECENT_PLAYBACK_PATH):
            fp = root / extra
            if fp.is_file():
                files[extra] = fp.read_bytes()
        quote_dict = {'kind': 'action', 'before': 100, 'reserved': 10, 'total': 10}
        if cluster_beat_count > 1:
            quote_dict.update({'cluster_seal': True, 'cluster_beat_count': cluster_beat_count, 'provisional_stamina_used': 10})
        body = {
            'messages': [{'kind': 'narration', 'speaker': '', 'text': prose}],
            'present': ['徐志北', '沈知韫', '苏婉青', '徐念薇', '徐承邺'],
            'cast': ['徐志北', '沈知韫', '苏婉青', '徐念薇', '徐承邺'],
            'selection': {'option_id': 'custom', 'text': '顺势试探'},
            'audit': {'reservation': {'status': 'held', 'quote': quote_dict}},
            'cost_policy': {'category_policy': 'free', 'required_category': ''},
            'cluster_beat_count': cluster_beat_count,
            'resolution': {
                'category': category,
                'basis': '按正文实际互动与身体推进核定当前烈度',
                'clock': {'day': 1, 'time': '10:15', 'basis': '本段互动与对话自然推进约十五分钟'},
                'events': list(raw_events or []),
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
            },
        }
        return sp.resolution(root, files, body)


class ShameOverhaulTests(unittest.TestCase):
    def test_01_p0_shame19_cooldown_persistence_calc_notes_and_lv4_imm2(self):
        # 1. default_mechanics & normalize_state preserve & sanitize shame19_last_action
        mech0 = save_store.default_mechanics()
        self.assertIn('shame19_last_action', mech0)
        self.assertEqual(mech0['shame19_last_action'], {})

        raw_st = save_store.default_state()
        raw_st['mechanics']['shame19_last_action'] = {
            '沈知韫': 3,
            '苏婉青': '5',
            '徐念薇': -2,
            '徐承邺': 4,
            '无效': 1,
        }
        norm = save_store.normalize_state(raw_st)
        self.assertEqual(norm['mechanics']['shame19_last_action'], {'沈知韫': 3, '苏婉青': 5})

        # Full save_bundle -> load_bundle round-trip preserves cooldown map (zero Schema break)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mem_dir = root / '存档'
            mem_dir.mkdir(parents=True, exist_ok=True)
            st = save_store.default_state()
            st['mechanics']['shame19_last_action'] = {'沈知韫': 7}
            save_store.save_bundle(root, st, save_store.default_memory_store())
            loaded_st, _, _ = save_store.load_bundle(root)
            self.assertEqual(loaded_st['version'], save_store.SAVE_SCHEMA_VERSION)
            self.assertEqual(loaded_st['mechanics']['shame19_last_action'], {'沈知韫': 7})

        # 2. process_shame_system 1-turn cooldown: action 1 hits, action 2 blocked, action 3 hits
        with tempfile.TemporaryDirectory() as td:
            mem_file = Path(td) / 'mem.txt'
            st = save_store.default_state()
            st['panels']['沈知韫'].update({'羞耻': 95, '堕落': 0, '被动': 0})
            mem_file.write_text(save_store.render_memory_txt(st, save_store.default_memory_store()), encoding='utf-8')

            used1, notes1 = {}, []
            res1 = ic.process_shame_system(
                {'沈知韫': ['心理破冰_暧昧试探']}, str(mem_file),
                shame19_last_action={}, current_action=1,
                shame19_used_out=used1, calc_notes_out=notes1,
            )
            self.assertEqual(used1.get('沈知韫'), 1)
            self.assertEqual(res1.get('沈知韫'), 94)
            st['panels']['沈知韫']['羞耻'] = res1['沈知韫']
            mem_file.write_text(save_store.render_memory_txt(st, save_store.default_memory_store()), encoding='utf-8')

            used2, notes2 = {}, []
            res2 = ic.process_shame_system(
                {'沈知韫': ['心理破冰_暧昧试探']}, str(mem_file),
                shame19_last_action=used1, current_action=2,
                shame19_used_out=used2, calc_notes_out=notes2,
            )
            self.assertEqual(used2, {})
            self.assertNotIn('沈知韫', res2)
            self.assertTrue(any('心理破冰冷却中' in n['text'] for n in notes2), notes2)

            used3, notes3 = {}, []
            res3 = ic.process_shame_system(
                {'沈知韫': ['心理破冰_暧昧试探']}, str(mem_file),
                shame19_last_action=used1, current_action=3,
                shame19_used_out=used3, calc_notes_out=notes3,
            )
            self.assertEqual(used3.get('沈知韫'), 3)
            self.assertEqual(res3.get('沈知韫'), 93)

            # Outside >70 window (shame == 70): no drop
            st['panels']['沈知韫']['羞耻'] = 70
            mem_file.write_text(save_store.render_memory_txt(st, save_store.default_memory_store()), encoding='utf-8')
            used4 = {}
            res4 = ic.process_shame_system(
                {'沈知韫': ['心理破冰_暧昧试探']}, str(mem_file),
                shame19_last_action={}, current_action=10, shame19_used_out=used4,
            )
            self.assertEqual(used4, {})
            self.assertNotIn('沈知韫', res4)

            # 3. SHAME_14 calc_notes & shame_cap clamp
            st['mechanics']['depravity_unlocked_caps']['沈知韫'] = 60
            st['panels']['沈知韫'].update({'羞耻': 30, '堕落': 50})  # cap = 100 - 30 = 70
            mem_file.write_text(save_store.render_memory_txt(st, save_store.default_memory_store()), encoding='utf-8')
            notes14 = []
            res14 = ic.process_shame_system({'沈知韫': ['耻感反弹_苏醒']}, str(mem_file), calc_notes_out=notes14)
            self.assertTrue(any('耻感反弹' in n['text'] and n.get('level') == 'warn' for n in notes14), notes14)
            sh_after14 = res14['沈知韫']
            self.assertLessEqual(sh_after14, 70)
            self.assertGreater(sh_after14, 30)

            # 4. SHAME_15 Lv.4 * 0.8 vs Lv.2 * 0.7 (using C烈度_重度 + 首次 base -6: -4 vs -5)
            tag_sh15 = ic._event_tag('SHAME_15')
            tag_sh17 = ic._event_tag('SHAME_17')
            st_lv2 = save_store.default_state()
            st_lv2['panels']['沈知韫'].update({'羞耻': 80, '堕落': 0, '被动': 2})
            mem_file.write_text(save_store.render_memory_txt(st_lv2, save_store.default_memory_store()), encoding='utf-8')
            notes_lv2 = []
            sh_lv2 = ic.process_shame_system(
                {'沈知韫': ['C烈度_重度', tag_sh17, tag_sh15]}, str(mem_file),
                privacy='locked_private', calc_notes_out=notes_lv2,
            )['沈知韫']

            st_lv4 = save_store.default_state()
            st_lv4['panels']['沈知韫'].update({'羞耻': 80, '堕落': 0, '被动': 4})
            mem_file.write_text(save_store.render_memory_txt(st_lv4, save_store.default_memory_store()), encoding='utf-8')
            notes_lv4 = []
            sh_lv4 = ic.process_shame_system(
                {'沈知韫': ['C烈度_重度', tag_sh17, tag_sh15]}, str(mem_file),
                privacy='locked_private', calc_notes_out=notes_lv4,
            )['沈知韫']
            self.assertEqual(sh_lv2, 76)
            self.assertEqual(sh_lv4, 75)
            self.assertLess(sh_lv4, sh_lv2, f'Lv.4 ×0.8 should drop more shame than Lv.2 ×0.7 ({sh_lv4} vs {sh_lv2})')
            self.assertTrue(any('Lv.4优待' in n['text'] for n in notes_lv4), notes_lv4)

    def test_02_p0_admit_tags_bidirectional_shame19_7_guards_and_shame07(self):
        # 1. Five authentic literary flirt/blush/slip passages admit SHAME_19
        good_samples = [
            '她呼吸骤停半拍，冷白的耳根瞬间漫开一层刺眼的薄红。',
            '你压低声音在耳畔调侃两句，她抿紧唇瓣，耳尖悄然泛红。',
            '她踩着细高跟偏腿落座，黑丝裙摆滑开半寸，慌忙抬手压住裙角。',
            '领口顺势滑开半寸露出冷白锁骨，她神色微僵、耳根发热。',
            '提到昨晚没睡好时她心虚躲闪，白皙脖颈瞬间漫上一层薄粉。',
        ]
        for prose in good_samples:
            facts = _make_facts([{'kind': 'narration', 'speaker': '', 'text': prose}], ['沈知韫'], category='A', intimate=False)
            admitted = sp._admit_tags(ic, ['心理破冰_暧昧试探'], '沈知韫', prose, facts, 'A', False)
            self.assertEqual(admitted, ['心理破冰_暧昧试探'], prose)

        # 2. Plain daily tea & hard rejection block SHAME_19
        bad_sh19 = [
            '她把温热清茶稳稳放到桌角，顺手核对完上午的财务报表。',
            '她一把推开你冷声喝止，让你立刻滚出去。',
            '她面不改色毫无波澜地合上文件夹，并未脸红。',
        ]
        for prose in bad_sh19:
            facts = _make_facts([{'kind': 'narration', 'speaker': '', 'text': prose}], ['沈知韫'], category='A', intimate=False)
            admitted = sp._admit_tags(ic, ['心理破冰_暧昧试探'], '沈知韫', prose, facts, 'A', False)
            self.assertEqual(admitted, [], prose)

        # 3. Plain daily tea blocks ALL 7 high-risk SHAME tags
        tea_prose = '客厅里茶香平稳，苏婉青递来一杯温茶，两人平静聊起家常安排。'
        all7 = [
            '死亡查岗_抗拒期', '无意识被侵_苏醒发现', '无意识锁定',
            '事件死寂锁定', '解离保护', '耻感反弹_苏醒', '意外撞破_私密自渎',
        ]
        facts_tea = _make_facts([{'kind': 'narration', 'speaker': '', 'text': tea_prose}], ['苏婉青'], category='A', intimate=False)
        self.assertEqual(sp._admit_tags(ic, all7, '苏婉青', tea_prose, facts_tea, 'A', False), [])

        # 4. Authentic factual evidence admits each of the 7 high-risk SHAME tags
        auth_cases = [
            ('死亡查岗_抗拒期', '徐承邺的查岗电话忽然响起，门外脚步逼近，你偏在此时扣紧她腰际压低声线挑逗。', 'C', True),
            ('无意识被侵_苏醒发现', '她迷糊醒来睁开眼，察觉裙摆凌乱、腿根湿腻酸痛，顿时明白昏睡时被人动过手脚。', 'A', False),
            ('无意识锁定', '药效与烈酒涌上，她彻底醉倒昏睡过去，不省人事失去意识。', 'C', True),
            ('事件死寂锁定', '她整个人彻底僵死麻木，像木偶般毫无反应，眼神一片死水。', 'C', True),
            ('解离保护', '她眼神空洞失焦，木然望着天花板，仿佛灵魂抽离般隔着一层膜。', 'C', True),
            ('耻感反弹_苏醒', '失守半拍后她骤然回神清醒过来，满心强烈自厌与难堪，猛地推开你。', 'B', True),
            ('意外撞破_私密自渎', '你推门撞见她独自躲在被角自慰泄欲，指尖还沾着未干水渍被抓个正着。', 'B', False),
        ]
        for tag, prose, cat, intl in auth_cases:
            facts = _make_facts([{'kind': 'narration', 'speaker': '', 'text': prose}], ['苏婉青'], category=cat, intimate=intl)
            admitted = sp._admit_tags(ic, [tag], '苏婉青', prose, facts, cat, intl)
            self.assertEqual(admitted, [tag], f'Authentic prose must admit {tag}')

        # Negative sentence for SHAME_20 must be blocked
        neg20 = '你推门进来时她并没有自慰，只是撞见她在收拾水杯擦干桌角水渍。'
        facts_n20 = _make_facts([{'kind': 'narration', 'speaker': '', 'text': neg20}], ['苏婉青'], category='A', intimate=False)
        self.assertEqual(sp._admit_tags(ic, ['意外撞破_私密自渎'], '苏婉青', neg20, facts_n20, 'A', False), [])

        # 5. End-to-end resolution(): Hard-reject 徐承邺 in shame/ds/affection/depravity groups
        xcy_prose = '徐承邺眉头一皱，冷声打断了谈话，气氛骤紧。'
        for grp, tag in (
            ('shame_events', '心理破冰_暧昧试探'),
            ('ds_events', '消耗_轻微焦虑'),
            ('affection_events', '社交微幅回馈'),
            ('depravity_events', '死亡查岗_沉沦期'),
        ):
            with self.assertRaises(rr.RoundError, msg=f'{grp} must reject target=徐承邺'):
                _run_resolution_e2e(
                    xcy_prose,
                    [{'group': grp, 'target': '徐承邺', 'tags': [tag], 'evidence': xcy_prose}],
                    category='A',
                )

        # 6. v2 catalog omits SHAME_07; single SHAME_07 emission gracefully downgrades to SHAME_06
        cat_v2 = sc.compile_event_catalog(ROOT, live_mode=True, settlement_policy='v2')
        self.assertNotIn('内射_首次核爆', cat_v2.get('shame_events', []))
        cp_prose = '失控刹那滚烫浊液尽数射进她深处内射成片，她失神颤栗不止。'
        out_cp = _run_resolution_e2e(
            cp_prose,
            [{'group': 'shame_events', 'target': '沈知韫', 'tags': ['内射_首次核爆'], 'evidence': cp_prose}],
            category='C', intimate=True,
        )
        sh_cp = out_cp['events']['shame_events'].get('沈知韫', [])
        self.assertNotIn('内射_首次核爆', sh_cp)
        self.assertIn('内射_常规', sh_cp)

        # 7. cluster_beat_count >= 3 widens shame_events budget to 3
        cluster_prose = '门外徐承邺查岗电话逼近时，你褪去沈知韫外衣紧贴揉抚敏感处并深吻压制，滚烫浊液最终射入深处内射。'
        out_cl = _run_resolution_e2e(
            cluster_prose,
            [{'group': 'shame_events', 'target': '沈知韫', 'tags': ['C烈度_深度', '内射_常规', '死亡查岗_抗拒期'], 'evidence': cluster_prose}],
            category='C', intimate=True, cluster_beat_count=3,
        )
        self.assertEqual(len(out_cl['events']['shame_events'].get('沈知韫', [])), 3)

    def test_03_p1_stage1_shame_five_tiers_and_acute_shame_divergence(self):
        def _brief_for(heroine, panel_upd, *, ac=0):
            st = save_store.default_state()
            st['panels'][heroine].update(panel_upd)
            st['intimate']['acute_shame'][heroine] = ac
            st['presence']['徐志北'] = '徐家主宅'
            st['presence'][heroine] = '徐家主宅'
            view = {
                'location': '徐家主宅',
                'cast': ['徐志北', heroine],
                'panels': st['panels'],
                'intimate': st['intimate'],
                'npc_mind': st['npc_mind'],
                'mechanics': st['mechanics'],
                'presence': st['presence'],
            }
            return sc.compile_state_qualitative_brief(view, '', root=ROOT)

        # 5 long-term shame tiers produce 5 pairwise distinct Zone 2 lines with zero raw shame digits
        tiers = {}
        for sh_val in (95, 80, 55, 28, 10):
            brief = _brief_for('沈知韫', {'好感': 60, '堕落': 10, '欲望': 10, '羞耻': sh_val})
            tiers[sh_val] = brief
            self.assertIn('长期羞耻防线：', brief)
            self.assertNotIn(str(sh_val), brief)
        self.assertEqual(len(set(tiers.values())), 5, 'All 5 long-term shame tiers must be distinct')

        # High-wall >=90 is persona-specific across the 3 heroines
        walls = {h: _brief_for(h, {'好感': 40, '堕落': 0, '欲望': 0, '羞耻': 95}) for h in ('沈知韫', '苏婉青', '徐念薇')}
        self.assertIn('血缘母职体面高墙森严', walls['沈知韫'])
        self.assertIn('大嫂名分与婚戒防线紧绷', walls['苏婉青'])
        self.assertIn('精神洁癖与姐弟界线分明', walls['徐念薇'])

        # 16..39 tier forks on aff < 45 vs aff >= 45
        b_lo = _brief_for('苏婉青', {'好感': 30, '堕落': 25, '羞耻': 28})
        b_hi = _brief_for('苏婉青', {'好感': 65, '堕落': 25, '羞耻': 28})
        self.assertIn('麻木冷硬', b_lo)
        self.assertIn('自然纵容', b_hi)

        # acute_shame >= 45 forks by depravity & affection
        b_early = _brief_for('沈知韫', {'好感': 60, '堕落': 10, '羞耻': 40, '欲望': 40}, ac=60)
        b_mid = _brief_for('沈知韫', {'好感': 65, '堕落': 45, '羞耻': 40, '欲望': 40}, ac=60)
        b_late = _brief_for('沈知韫', {'好感': 75, '堕落': 70, '羞耻': 40, '欲望': 40}, ac=60)
        b_humil = _brief_for('沈知韫', {'好感': 30, '堕落': 75, '羞耻': 40, '欲望': 40}, ac=60)
        self.assertIn('此刻羞耻与自厌感强烈翻涌', b_early)
        self.assertNotIn('背德反差快感', b_early)
        self.assertIn('此刻羞耻与自厌感强烈翻涌', b_mid)
        self.assertIn('隐秘背德躁热', b_mid)
        self.assertIn('背德反差快感', b_late)
        self.assertNotIn('自厌感强烈翻涌', b_late)
        self.assertIn('此刻羞耻与自厌感强烈翻涌', b_humil)
        self.assertNotIn('背德反差快感', b_humil)

    def test_04_p1_tension_relation_options_wardrobe_and_physiology_export(self):
        # 1. compute_tension_profile: high shame only raises inhibition; high dep or low shame+des raises approach
        base_hi = ic.compute_tension_profile('沈知韫', cur_aff=70, cur_shame=75, cur_des=50, cur_dep=10, acute_shame=0)
        ac_hi = ic.compute_tension_profile('沈知韫', cur_aff=70, cur_shame=75, cur_des=50, cur_dep=10, acute_shame=64)
        self.assertEqual(ac_hi['approach'], base_hi['approach'])
        self.assertGreater(ac_hi['inhibition'], base_hi['inhibition'])

        base_dep = ic.compute_tension_profile('沈知韫', cur_aff=70, cur_shame=40, cur_des=30, cur_dep=65, acute_shame=0)
        ac_dep = ic.compute_tension_profile('沈知韫', cur_aff=70, cur_shame=40, cur_des=30, cur_dep=65, acute_shame=60)
        self.assertEqual(ac_dep['inhibition'], base_dep['inhibition'])
        self.assertEqual(ac_dep['approach'] - base_dep['approach'], 10)

        base_lsh = ic.compute_tension_profile('苏婉青', cur_aff=60, cur_shame=45, cur_des=50, cur_dep=20, acute_shame=0)
        ac_lsh = ic.compute_tension_profile('苏婉青', cur_aff=60, cur_shame=45, cur_des=50, cur_dep=20, acute_shame=48)
        self.assertEqual(ac_lsh['approach'] - base_lsh['approach'], 8)

        # 2. relation_options: early high-shame still locks to {'pause'}; late accomplice unlocks + offers acute_shame_tease
        p_early = ic.compute_tension_profile('沈知韫', cur_aff=60, cur_shame=100, cur_des=20, cur_dep=0, acute_shame=50)
        ro_early = ic.relation_options(
            '沈知韫', p_early, affection=60, shame=100, depravity=0, passive=1, energy=90,
            privacy='locked_private', room=['徐志北', '沈知韫'], mind={}, mechanics={}, intimate={},
        )
        self.assertEqual({o['id'] for o in ro_early['options']}, {'pause'})

        p_humil = ic.compute_tension_profile('沈知韫', cur_aff=30, cur_shame=35, cur_des=40, cur_dep=70, acute_shame=50)
        ro_humil = ic.relation_options(
            '沈知韫', p_humil, affection=30, shame=35, depravity=70, passive=2, energy=90,
            privacy='locked_private', room=['徐志北', '沈知韫'], mind={}, mechanics={}, intimate={},
        )
        self.assertEqual({o['id'] for o in ro_humil['options']}, {'pause'})

        p_late = ic.compute_tension_profile('沈知韫', cur_aff=85, cur_shame=35, cur_des=50, cur_dep=75, acute_shame=55)
        ro_late = ic.relation_options(
            '沈知韫', p_late, affection=85, shame=35, depravity=75, passive=3, energy=90,
            privacy='locked_private', room=['徐志北', '沈知韫'], mind={}, mechanics={}, intimate={},
        )
        late_ids = {o['id'] for o in ro_late['options']}
        self.assertNotEqual(late_ids, {'pause'})
        self.assertIn('acute_shame_tease', late_ids)

        # 3. evaluate_wardrobe_wear_gate actively consumes shame while preserving first-wear & public ironclads
        wd2 = {'wardrobe': {'slot': 'outer', 'boldness': 2, 'layer': 'outer', 'public_ok': False}, 'worn_count': 0}
        wd3 = {'wardrobe': {'slot': 'outer', 'boldness': 3, 'layer': 'outer', 'public_ok': False}, 'worn_count': 0}
        st_w = save_store.default_state()
        st_w['panels']['苏婉青'].update({'好感': 58, '堕落': 0, '欲望': 10, '羞耻': 95})
        self.assertEqual(ic.evaluate_wardrobe_wear_gate(st_w, '苏婉青', wd2, privacy='locked_private')['story_stance'], 'reluctant_negotiate')

        st_w['panels']['苏婉青'].update({'好感': 40, '堕落': 0, '欲望': 10, '羞耻': 50})
        g2_low_sh = ic.evaluate_wardrobe_wear_gate(st_w, '苏婉青', wd2, privacy='locked_private')
        self.assertEqual(g2_low_sh['story_stance'], 'flustered_comply')
        self.assertFalse(g2_low_sh['direct_allowed'])

        st_w['panels']['苏婉青'].update({'好感': 40, '堕落': 0, '欲望': 10, '羞耻': 30})
        wd2_worn = copy.deepcopy(wd2)
        wd2_worn['worn_count'] = 1
        g2_worn = ic.evaluate_wardrobe_wear_gate(st_w, '苏婉青', wd2_worn, privacy='locked_private')
        self.assertEqual(g2_worn['story_stance'], 'willing')
        self.assertFalse(g2_worn['direct_allowed'])

        st_w['panels']['苏婉青'].update({'好感': 70, '堕落': 5, '欲望': 10, '羞耻': 95})
        self.assertEqual(ic.evaluate_wardrobe_wear_gate(st_w, '苏婉青', wd3, privacy='locked_private')['story_stance'], 'refuse')

        st_w['panels']['苏婉青'].update({'好感': 58, '堕落': 5, '欲望': 10, '羞耻': 35})
        g3_priv = ic.evaluate_wardrobe_wear_gate(st_w, '苏婉青', wd3, privacy='locked_private')
        g3_pub = ic.evaluate_wardrobe_wear_gate(st_w, '苏婉青', wd3, privacy='open_public')
        self.assertEqual(g3_priv['story_stance'], 'flustered_comply')
        self.assertFalse(g3_priv['direct_allowed'])
        self.assertEqual(g3_pub['story_stance'], 'refuse')

        # 4. interaction_runtime.view() exposes integer acute_shame alongside acute_shame_active
        with tempfile.TemporaryDirectory() as td:
            root_v = fixture(Path(td) / 'proj_v')
            st_v, mem_v, rec_v = save_store.load_bundle(root_v)
            st_v['intimate']['acute_shame']['沈知韫'] = 62
            save_store.save_bundle(root_v, st_v, mem_v, rec_v)
            view_v = ir.view(rr.RoundStore(root_v))
            phys_shen = view_v['physiology']['沈知韫']
            self.assertEqual(phys_shen.get('acute_shame'), 62)
            self.assertTrue(phys_shen.get('acute_shame_active'))

    def test_05_p2_voice_director_shen_fingerprint_beats_and_headroom(self):
        # 1. Voice Director shame cues (fatigue guard, acute_surge vs acute_contrast, high_shame_intimate, 0 static bloat)
        panels = {
            '沈知韫': {'体力': 80, '羞耻': 85, '堕落': 20},
            '苏婉青': {'体力': 80, '羞耻': 30, '堕落': 70},
            '徐念薇': {'体力': 30, '羞耻': 85, '堕落': 20},
        }
        tiers = vd.build_heroine_shame_voice_tiers(
            panels, ['沈知韫', '苏婉青', '徐念薇'],
            acute_shame_map={'沈知韫': 0, '苏婉青': 55, '徐念薇': 60},
            intimate_active=True,
        )
        self.assertEqual(tiers['沈知韫']['tier'], 'high_shame_intimate')
        self.assertEqual(tiers['苏婉青']['tier'], 'acute_contrast')
        self.assertNotIn('徐念薇', tiers)  # stamina 30 <= 35 guard!

        tiers_surge = vd.build_heroine_shame_voice_tiers(
            {'沈知韫': {'体力': 80, '羞耻': 85, '堕落': 15}},
            ['沈知韫'], acute_shame_map={'沈知韫': 50}, intimate_active=False,
        )
        self.assertEqual(tiers_surge['沈知韫']['tier'], 'acute_surge')
        msgs = [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '出去把门带上。'}]
        self.assertTrue(vd.should_run_voice_director('smart', tier='free', messages=msgs, shame_tiers=tiers_surge))
        sys_no, usr_no = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s3-pro-free')
        sys_sh, usr_sh = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s3-pro-free', shame_tiers=tiers_surge)
        self.assertEqual(sys_no, sys_sh, 'shame_cues must add 0 chars to static Voice Director system_prompt')
        self.assertIn('shame_cues', json.loads(usr_sh))
        self.assertNotIn('shame_cues', json.loads(usr_no))

        # 2. Shen Zhiyun public_mask_acute_shame fingerprint (+10 on open_public/semi_open/public_mask, 0 on plain thin_wall)
        self.assertEqual(ic.HEROINE_PHYS_PROFILE['沈知韫']['public_mask_acute_shame'], 10)
        st_shen = save_store.default_state()
        st_shen['intimate']['privacy'] = 'open_public'
        ic.advance_intimate_state(
            st_shen,
            {'shame_events': {'沈知韫': ['C烈度_轻度'], '徐念薇': ['C烈度_轻度']}, 'ds_events': {}, 'affection_events': {}},
            category='C', location='公司', active_cast=['徐志北', '沈知韫', '徐念薇'],
        )
        self.assertEqual(st_shen['intimate']['acute_shame']['沈知韫'], 42)  # 32 + 10
        self.assertEqual(st_shen['intimate']['acute_shame']['徐念薇'], 32)  # 32 + 0

        st_pm = save_store.default_state()
        st_pm['intimate']['privacy'] = 'thin_wall'
        st_pm['intimate']['public_mask']['沈知韫'] = {'turns': 2, 'reason': 'aftermath'}
        ic.advance_intimate_state(
            st_pm,
            {'shame_events': {'沈知韫': ['C烈度_轻度']}, 'ds_events': {}, 'affection_events': {}},
            category='C', location='公司', active_cast=['徐志北', '沈知韫'],
        )
        self.assertEqual(st_pm['intimate']['acute_shame']['沈知韫'], 38)  # 28 + 10

        # 3. 6 new low-shame contrast beats in 世界变故库.json
        wb = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        beats = wb['beats']
        self.assertGreaterEqual(len(beats), 119)
        self.assertGreaterEqual(len([b for b in beats if b.get('category') == 'erotic_accident']), 67)
        new_ids = {
            'BEAT-T3-EROTIC-SHEN-SH45-PUBLICMASK',
            'BEAT-T3-EROTIC-SHEN-SH35-UNDERCLOTH',
            'BEAT-T3-EROTIC-SU-SH45-DOORAJAR',
            'BEAT-T3-EROTIC-SU-SH35-RINGCONTRAST',
            'BEAT-T3-EROTIC-WEI-SH45-MIRRORPOSE',
            'BEAT-T3-EROTIC-WEI-SH35-HALLWAYWHISPER',
        }
        found = {b['id']: b for b in beats if b.get('id') in new_ids}
        self.assertEqual(set(found.keys()), new_ids)
        for bid, b in found.items():
            self.assertIn(b['max_shame'], (35, 45), bid)

        # 4. Static prompt headroom strictly inside dev-guardrails.md redlines
        st_hr = save_store.default_state()
        z0 = sc.build_zone0_global(ROOT)
        z1_norm = sc.build_zone1_scene(ROOT, st_hr, ['沈知韫', '苏婉青', '徐念薇'])
        z1_surv = sc.build_zone1_scene(ROOT, st_hr, ['沈知韫', '苏婉青', '徐念薇', '徐承邺'])
        spec = sc.build_settlement_spec(
            ROOT, st_hr, {}, '测试', {}, None, '', {},
            {'memory_round': 1}, '', {}, {}, '',
        )
        self.assertLess(len(z0), 8500, f'Zone 0 too large: {len(z0)}')
        self.assertLess(len(z1_norm), 6400, f'Zone 1 normal too large: {len(z1_norm)}')
        self.assertLess(len(z1_surv), 7100, f'Zone 1 surv too large: {len(z1_surv)}')
        self.assertLess(len(spec['system_prompt']), 10600, f'Stage 2 static too large: {len(spec["system_prompt"])}')


if __name__ == '__main__':
    unittest.main(verbosity=2)
