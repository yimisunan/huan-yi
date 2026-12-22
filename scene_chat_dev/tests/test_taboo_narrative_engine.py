import copy
import json
import unittest
from pathlib import Path

import injection_core as ic
import save_store
import story_compiler as sc
import story_progression as sp

ROOT = Path(__file__).resolve().parents[2]


def _make_state(
    *,
    location='徐家主宅',
    cast=('沈知韫',),
    privacy='open_public',
    intimate_active=False,
    panels=None,
    intimate_extra=None,
    contact_stopped=False,
):
    cast_list = list(cast)
    default_panels = [
        '[系统宿主] 积分 50 | 经验值 10 | 体力 90 | 魅力 65 | 商业嗅觉 10',
        '[沈知韫] 好感 50 | 堕落 0 | 欲望 10 | 羞耻 95 | 体力 90 | 高潮 0% | 内射 0次 | 怀孕 False | 被动 Lv.0',
        '[苏婉青] 好感 50 | 堕落 0 | 欲望 10 | 羞耻 92 | 体力 90 | 高潮 0% | 内射 0次 | 怀孕 False | 被动 Lv.0',
        '[徐念薇] 好感 50 | 堕落 0 | 欲望 10 | 羞耻 95 | 体力 90 | 高潮 0% | 内射 0次 | 怀孕 False | 被动 Lv.0',
    ]
    intl = {
        'scene_active': intimate_active,
        'session_beats': 2 if intimate_active else 0,
        'privacy': privacy,
        'present_actors': list(cast_list),
    }
    if isinstance(intimate_extra, dict):
        intl.update(intimate_extra)
    return {
        'location': location,
        'weekday': '周二',
        'cast': cast_list,
        'panels': panels if panels is not None else default_panels,
        'presence': {h: {'location': location} for h in cast_list},
        'intimate': intl,
        'tasks': [],
        'items': [],
        'deployed_items': [],
        'contact_stopped': contact_stopped,
    }


def _build_delta_dict(
    state,
    text='喝杯茶聊两句',
    *,
    selected=None,
    history=(),
    analysis_history=None,
    include_full_anchor=True,
    scene_turns=2,
    mode='dual_stream_v2',
):
    proj = {'text': '【L1】测试场景', 'meta': {}}
    raw = sc.build_user_delta(
        ROOT,
        state,
        proj,
        list(history),
        list(history),
        text,
        selected,
        None,
        None,
        {'before': 90},
        {'clock': {'day': 2, 'time': '19:30'}, 'action_index': 2},
        '',
        include_full_anchor=include_full_anchor,
        mode=mode,
        director_roll={'scene_turns_in_place': scene_turns},
        protagonist_style='natural',
        analysis_history=analysis_history,
    )
    return json.loads(raw)


class TabooNarrativeEngineTests(unittest.TestCase):
    def test_static_headroom_and_dynamic_outfit_anchors(self):
        # 1. All 3 Zone 0 protagonist styles stay well below 8,500 chars and exclude narrative.intimate & '眼线'
        for style in ('natural', 'faithful', 'silent'):
            z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style=style)
            self.assertLess(len(z0), 8500)
            self.assertNotIn('narrative.intimate', z0)
            self.assertNotIn('眼线', z0)

        # 2. All 3 heroines in 角色类.json defer to dynamic outfit anchor
        roles = json.loads((ROOT / 'txt文件/知识库/角色类.json').read_text(encoding='utf-8'))
        by_name = {e['name']: e['content'] for e in roles['data']['entries']}
        for h in ('沈知韫', '苏婉青', '徐念薇'):
            self.assertIn('以动态着装锚为准', by_name[h])
            self.assertIn('[深渊共犯]', by_name[h])

        # 3. Locked Zone 1 personas (including multi-cast with Xu Nianwei) strictly honor secret desensitization
        z1_su_xu_locked = sc.build_zone1_scene(
            ROOT,
            {
                'location': '徐家主宅',
                'cast': ['苏婉青', '徐念薇'],
                'panels': [
                    '[苏婉青] 好感 50 | 羞耻 96 | 堕落 0 | 欲望 0 | 体力 100',
                    '[徐念薇] 好感 50 | 羞耻 96 | 堕落 0 | 欲望 0 | 体力 100',
                ],
                'mechanics': {'secrets_unlocked': []},
            },
            ['苏婉青', '徐念薇'], [], '', mode='dual_stream_v2',
        ).split('【本场激活监视叙事裁决】')[0]
        for forbidden in ('眼线', '盯梢', '被揭穿'):
            self.assertNotIn(forbidden, z1_su_xu_locked)

        z1_shen_locked = sc.build_zone1_scene(
            ROOT,
            {'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': ['[沈知韫] 好感 82 | 羞耻 98 | 堕落 0 | 欲望 0 | 体力 100'], 'mechanics': {'secrets_unlocked': []}},
            ['沈知韫'], [], '', mode='dual_stream_v2',
        )
        self.assertNotIn('深圳分部', z1_shen_locked)

        # 4. External commercial beats keep desensitized wording & decouple occurrence (min_biz == 0); host-acuity beat keeps min_biz >= 30
        beats = {b['id']: b for b in json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))['beats']}
        self.assertEqual(beats['BEAT-T2-SHEN-URGENT-AUDIT-CALL']['min_biz'], 0)
        self.assertNotIn('深圳分部那笔异常走账', beats['BEAT-T2-SHEN-URGENT-AUDIT-CALL']['objective_event'])
        self.assertEqual(beats['BEAT-T2-COMPANY-BOARD-DOCUMENT']['min_biz'], 0)
        self.assertNotIn('估值漏洞', beats['BEAT-T2-COMPANY-BOARD-DOCUMENT']['objective_event'])
        self.assertGreaterEqual(beats['BEAT-T2-SHEN-READ-HOST']['min_biz'], 30)

    def test_therapist_boilerplate_purged_from_compiler_outputs(self):
        banned = (
            '不能据此推断同意',
            '私下可直接商量需要或纠正做法',
            '举手就停',
            '独处和数值不代表愿意',
            '重新开始须另有双方意愿',
            '余温中可安静休息，照料须有明确接纳',
        )
        panels_high = [
            '[系统宿主] 积分 50 | 经验值 10 | 体力 90 | 魅力 85 | 商业嗅觉 10',
            '[沈知韫] 好感 85 | 堕落 35 | 欲望 70 | 羞耻 60 | 体力 85 | 高潮 30% | 内射 0次 | 怀孕 False | 被动 Lv.4',
        ]
        for active in (False, True):
            st = _make_state(
                cast=('沈知韫',),
                privacy='locked_private',
                intimate_active=active,
                panels=panels_high,
                intimate_extra={'afterglow_window': {'沈知韫': {'turns': 1}}},
            )
            d = _build_delta_dict(st, text='轻握她的手腕')
            blob = json.dumps(d, ensure_ascii=False)
            for phrase in banned:
                self.assertNotIn(phrase, blob, f'Banned therapist phrase leaked (active={active}): {phrase}')

    def test_p0_1_sanitized_history_enforces_wound_suppression_via_analysis_history(self):
        st_swq = _make_state(cast=('苏婉青',), location='市中心顶层公寓')
        raw_prior = [{
            'id': 's1',
            'messages': [
                {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '承邺刚才又发消息催我了。'},
                {'kind': 'thought', 'speaker': '徐志北', 'text': '把大哥的女人抢过来、掠夺养兄的领地才够痛快。'},
            ],
        }]
        # Simulate interaction_runtime stripping thoughts (keep_thought_turns=0) before passing to build_user_delta
        sanitized = sc.sanitize_history_for_context(raw_prior, keep_thought_turns=0)
        d_cool = _build_delta_dict(
            st_swq,
            text='瞥见她无名指上的婚戒',
            history=sanitized,
            analysis_history=raw_prior,
        )
        self.assertNotIn('protagonist_wound_trigger', d_cool)
        # Ensure accepted_history sent to model still does NOT contain stripped thoughts
        for turn in d_cool.get('accepted_history') or []:
            for msg in turn.get('messages') or []:
                self.assertNotEqual(msg.get('kind'), 'thought')

    def test_p0_2_dict_format_panels_parity_across_compiler_and_guardrail(self):
        st_dict = save_store.default_state()
        st_dict['panels']['沈知韫'].update({'好感': 92, '堕落': 68, '羞耻': 22, '欲望': 60, '被动': 4})
        st_dict['panels']['苏婉青'].update({'好感': 10, '堕落': 0, '羞耻': 95, '欲望': 0, '被动': 0})

        pm = sc._parse_panel_map(st_dict['panels'])
        self.assertEqual(pm['沈知韫']['堕落'], '68')
        self.assertEqual(pm['沈知韫']['被动'], 'Lv.4')

        flags = sc.compute_zone1_persona_flags({**st_dict, 'cast': ['沈知韫', '苏婉青']}, '')
        self.assertEqual(flags['char_stage']['沈知韫'], 'stage3')
        self.assertEqual(flags['char_stage']['苏婉青'], 'stage1')

        brief = sc.compile_state_qualitative_brief({**st_dict, 'cast': ['沈知韫'], 'location': '徐家主宅'}, '', root=ROOT)
        self.assertIn('病态母性独占', brief)

        # guardrail_check with dict panels (exact interaction_runtime:4532 path) must catch low-affection verbosity
        verbose_msgs = [
            {'kind': 'dialogue', 'speaker': '苏婉青', 'text': f'第{i}句试探的话。'}
            for i in range(1, 7)
        ]
        guard_dict = sc.guardrail_check(ROOT, '市中心顶层公寓', ['苏婉青'], verbose_msgs, panels=st_dict['panels'])
        self.assertTrue(any('人设话量软提示' in w for w in (guard_dict.get('warnings') or ())), guard_dict)

    def test_p1_1_zone1_stage_slicing_gates_abyss_accomplice_spine(self):
        for stage_name, panels, must_in, must_not in (
            (
                'stage1',
                ['[沈知韫] 好感 50 | 羞耻 98 | 堕落 0 | 欲望 0 | 体力 100'],
                ('[高墙]',),
                ('[撕扯]', '[深渊共犯]'),
            ),
            (
                'stage2',
                ['[沈知韫] 好感 80 | 羞耻 65 | 堕落 20 | 欲望 45 | 体力 100'],
                ('[高墙]', '[撕扯]'),
                ('[深渊共犯]',),
            ),
            (
                'stage3',
                ['[沈知韫] 好感 92 | 羞耻 30 | 堕落 50 | 欲望 65 | 体力 100'],
                ('[高墙]', '[撕扯]', '[深渊共犯]'),
                (),
            ),
        ):
            st = {'location': '公司', 'cast': ['沈知韫'], 'panels': panels, 'mechanics': {'secrets_unlocked': []}}
            z1 = sc.build_zone1_scene(ROOT, st, ['沈知韫'], [], '', mode='dual_stream_v2')
            for tok in must_in:
                self.assertIn(tok, z1, f'{stage_name} missing {tok}')
            for tok in must_not:
                self.assertNotIn(tok, z1, f'{stage_name} leaked {tok}')

    def test_p1_2_relation_options_wardrobe_gate_and_lv4_dual_compatibility(self):
        st = save_store.default_state()
        st['panels']['沈知韫'].update({'好感': 90, '羞耻': 40, '堕落': 60, '欲望': 50, '体力': 90, '被动': 4})
        st['intimate'].update({'privacy': 'locked_private', 'present_actors': ['沈知韫']})
        st['intimate']['control']['沈知韫'] = 25
        tp = ic.compute_tension_profile('沈知韫', cur_aff=90, cur_shame=40, cur_des=50, cur_dep=60, cur_passive=4, cur_sta=90, privacy='locked_private', control=25)
        opts = ic.relation_options(
            '沈知韫', tp, affection=90, shame=40, depravity=60, passive=4, energy=90,
            privacy='locked_private', room=['沈知韫'], mind=st['npc_mind']['沈知韫'],
            mechanics=st['mechanics'], intimate=st['intimate'], location='徐家主宅',
            clock={'day': 2, 'time': '22:00'}, weekday='周二', host_energy=90,
        )
        blob = json.dumps(opts, ensure_ascii=False)
        for banned in ('举手就停', '私下可直接商量需要或纠正做法', '两人商量一个暂停手势'):
            self.assertNotIn(banned, blob)
        by_id = {o['id']: o['label'] for o in opts['options']}
        self.assertEqual(by_id['follow'], '交还节奏')

        # Wardrobe gate story_reason clean of consent-manual boilerplate
        w_item = {'name': '蕾丝颈环', 'desc': '贴颈拘束', 'wardrobe': {'slot': 'neck', 'boldness': 4, 'layer': 'acc'}}
        gate = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', w_item, privacy='locked_private', in_story=True)
        self.assertNotIn('需要本人明确同意', gate['story_reason'])
        self.assertNotIn('随时可取下', gate['story_reason'])

        # Lv.4 arranged accepts BOTH new natural phrasing AND legacy '举手就停'
        lv4_snip = next(o['snippet'] for o in opts['options'] if o['id'] == 'lv4')
        st['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '常住'}
        st['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '常住'}
        for reply in ('好，这次由你来带节奏。', '好，这次由你来带节奏，举手就停。'):
            facts = []
            body = {
                'input': lv4_snip,
                'messages': [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': reply}],
                'audit': {'reservation': {'quote': {'before': 90}}},
            }
            sp._passive_facts(
                ic, st, body, ['沈知韫'], facts,
                {'affection_events': {}, 'ds_events': {}, 'shame_events': {}},
                'locked_private', False, {'day': 2, 'time': '22:00'},
            )
            self.assertTrue(any(f['kind'] == 'arranged' and f['lead'] == 'host' for f in facts), reply)

    def test_intimate_vocal_anchor_strictly_gated(self):
        st_daily = _make_state(cast=('沈知韫',), intimate_active=False)
        d_daily = _build_delta_dict(st_daily, text='聊聊天气')
        self.assertNotIn('亲密[D:]须边喘边说', d_daily.get('output_format', ''))

        st_intl = _make_state(cast=('沈知韫',), privacy='locked_private', intimate_active=True)
        d_t1 = _build_delta_dict(st_intl, text='继续贴近', include_full_anchor=True)
        d_t2 = _build_delta_dict(st_intl, text='继续贴近', include_full_anchor=False)
        self.assertIn('亲密[D:]须边喘边说', d_t1.get('output_format', ''))
        self.assertIn('亲密[D:]须边喘边说', d_t2.get('output_format', ''))

    def test_p1_4_regex_precision_negation_aliases_and_contact_stop(self):
        # 1. Early-game neutral greetings & injury sentences MUST stay silent
        st_xnw = _make_state(cast=('徐念薇',), location='大学', privacy='open_public', intimate_active=False)
        self.assertNotIn('taboo_friction_anchor', _build_delta_dict(st_xnw, text='二姐，今天课表安排得满吗', scene_turns=1))
        st_szy = _make_state(cast=('沈知韫',), location='公司', privacy='open_public', intimate_active=False)
        self.assertNotIn('taboo_friction_anchor', _build_delta_dict(st_szy, text='妈刚出门买菜去了，我去书房拿本书', scene_turns=1))
        self.assertNotIn('taboo_friction_anchor', _build_delta_dict(st_szy, text='我腿摔伤了，今天得去校医室涂药', scene_turns=2))
        self.assertNotIn('protagonist_wound_trigger', _build_delta_dict(st_szy, text='讨论一下天气和午餐菜单', scene_turns=1))

        # 2. Mid/late-game ambient floor (des>=45 or sh<=75 or dep>=20) remains active as approved
        panels_mid = [
            '[系统宿主] 积分 50 | 经验值 10 | 体力 90 | 魅力 65 | 商业嗅觉 10',
            '[沈知韫] 好感 70 | 堕落 22 | 欲望 20 | 羞耻 80 | 体力 90 | 高潮 0% | 内射 0次 | 怀孕 False | 被动 Lv.1',
        ]
        st_mid = _make_state(cast=('沈知韫',), location='徐家主宅', privacy='open_public', panels=panels_mid)
        self.assertIn('taboo_friction_anchor', _build_delta_dict(st_mid, text='喝杯茶聊两句'))

        # 3. Negated wound inputs MUST NOT misfire
        self.assertNotIn('protagonist_wound_trigger', _build_delta_dict(st_szy, text='今天别提承邺了，先看财报'))
        st_swq = _make_state(cast=('苏婉青',), location='市中心顶层公寓')
        self.assertNotIn('protagonist_wound_trigger', _build_delta_dict(st_swq, text='别戴戒指了，先去洗手做饭'))
        self.assertNotIn('protagonist_wound_trigger', _build_delta_dict(st_xnw, text='不用装乖了，把画笔递给我'))

        # 4. Multi-cast alias priority: '嫂子，大哥刚才是不是给你来电了？' MUST select Su Wanqing, not Shen Zhiyun
        st_duo = _make_state(cast=('沈知韫', '苏婉青'), location='徐家主宅')
        d_duo = _build_delta_dict(st_duo, text='嫂子，大哥刚才是不是给你来电了？')
        self.assertIn('掠夺养兄唯一合法领地', d_duo.get('protagonist_wound_trigger', ''))

        # 5. Xu Nianwei's own wound phrasing MUST match _PROTAGONIST_WOUND_MOTIF_RE & self-suppress next turn
        xnw_self_hit = [{
            'id': 's1',
            'messages': [
                {'kind': 'thought', 'speaker': '徐志北', 'text': '真想拉这位全宅唯一清醒者一同坠落。'},
            ],
        }]
        self.assertEqual(sc._count_recent_wound_hits(xnw_self_hit), 1)
        d_xnw_cool = _build_delta_dict(st_xnw, text='问她是不是早看穿我在装乖', history=xnw_self_hit)
        self.assertNotIn('protagonist_wound_trigger', d_xnw_cool)

        # Self-dismissal negation does NOT count as a repetitive obsession hit
        dismiss_turn = [{'id': 's2', 'messages': [{'kind': 'thought', 'speaker': '徐志北', 'text': '我早就不在乎那十二年错配的委屈了。'}]}]
        self.assertEqual(sc._count_recent_wound_hits(dismiss_turn), 0)

        # 6. contact_stopped('别停下来') is False; selected['text'] stop suppresses taboo_friction_anchor
        self.assertFalse(sc.contact_stopped('别停下来，继续'))
        self.assertTrue(sc.contact_stopped('先停一下'))
        st_intl = _make_state(cast=('沈知韫',), privacy='locked_private', intimate_active=True)
        d_sel_stop = _build_delta_dict(
            st_intl,
            text='顺着选项收手',
            selected={'option_id': 'A', 'text': '到此为止，先放缓停下'},
        )
        self.assertNotIn('taboo_friction_anchor', d_sel_stop)
        self.assertIn('即刻停手', d_sel_stop.get('contact_boundary', ''))

    def test_p1_5_single_prefix_parity_and_stage2_headroom(self):
        z0_single = sc.build_zone0_global(ROOT, mode='single_prefix_v2', protagonist_style='natural')
        self.assertNotIn('不从熟练度推断经历或意愿', z0_single)

        st_intl = _make_state(cast=('沈知韫',), privacy='locked_private', intimate_active=True)
        d_single = _build_delta_dict(st_intl, text='听说承邺又来施压了', mode='single_prefix_v2')
        self.assertIn('亲密dialogue须边喘边说', d_single.get('acting_anchor', ''))
        self.assertIn('thought(speaker=="徐志北")', d_single.get('protagonist_wound_trigger', ''))
        self.assertNotIn('[T:徐志北]', d_single.get('protagonist_wound_trigger', ''))

        # Stage 2 static headroom + 3-heroine wound exemption
        proj = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        s2_sys = sc.build_settlement_spec(
            ROOT, st_intl, proj, text='递水', selected={'segment_id': 's1', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 2},
            runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text='', resolution_policy={'category_policy': 'fixed_option', 'required_category': 'A'},
            output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
        )['system_prompt']
        self.assertLess(len(s2_sys), 10520, f'Stage 2 static headroom too tight: {len(s2_sys)}')
        self.assertIn('三向禁忌暗涌念头', s2_sys)

    def test_p2_malformed_legacy_fields_three_heroine_and_dynamic_outfit(self):
        # 1. Malformed afterglow_window / public_mask / acute_shame MUST NOT crash
        for bad_extra in (
            {'afterglow_window': {'沈知韫': 1}, 'public_mask': {'沈知韫': 2}, 'acute_shame': {'沈知韫': {'val': 50}}},
            {'afterglow_window': 'bad', 'public_mask': {'沈知韫': {'turns': 'bad'}}, 'acute_shame': 'bad'},
        ):
            st_bad = _make_state(cast=('沈知韫',), intimate_extra=bad_extra)
            d_bad = _build_delta_dict(st_bad, text='整理桌面')
            self.assertIsInstance(d_bad, dict)

        # 2. 3-heroine scene targeting Xu Nianwei MUST NOT drop Xu Nianwei
        panels_3 = [
            '[系统宿主] 积分 50 | 经验值 10 | 体力 90 | 魅力 65 | 商业嗅觉 10',
            '[沈知韫] 好感 50 | 堕落 0 | 欲望 10 | 羞耻 95 | 体力 90 | 高潮 0% | 内射 0次 | 怀孕 False | 被动 Lv.0',
            '[苏婉青] 好感 50 | 堕落 0 | 欲望 10 | 羞耻 92 | 体力 90 | 高潮 0% | 内射 0次 | 怀孕 False | 被动 Lv.0',
            '[徐念薇] 好感 80 | 堕落 40 | 欲望 70 | 羞耻 30 | 体力 90 | 高潮 0% | 内射 0次 | 怀孕 False | 被动 Lv.2',
        ]
        st_3 = _make_state(
            cast=('沈知韫', '苏婉青', '徐念薇'),
            panels=panels_3,
            intimate_extra={
                'afterglow_window': {'沈知韫': {'turns': 1}, '苏婉青': {'turns': 1}, '徐念薇': {'turns': 1}},
            },
        )
        d_3 = _build_delta_dict(st_3, text='借着递画稿轻抚徐念薇的腰')
        self.assertIn('姐弟名分', d_3.get('taboo_friction_anchor', ''))
        self.assertIn('徐念薇', d_3.get('post_transgression_dissonance', ''))

        # 3. cycle_heroine_daily_outfit clears opening_outfits override + 8-slot feet deduplicates shoes
        st_out = save_store.default_state()
        st_out['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '常住'}
        st_out['intimate']['attire']['沈知韫'] = {
            'outfit': '淡紫缎面居家服与露趾拖鞋',
            'state': 'neat',
            'gifted_items': [],
            'outfit_ctx': {'text': '淡紫缎面居家服与露趾拖鞋', 'nature': 'home', 'day': 1, 'min': 720, 'loc': '徐家主宅'},
        }
        # Equip custom feet item while opening_outfits is active -> must strip '与露趾拖鞋' (no double shoes!)
        st_out['intimate']['wardrobe']['沈知韫']['owned'].append({
            'id': 'WD-FEET-1',
            'name': '漆皮红底细高跟',
            'wardrobe': {'slot': 'feet', 'layer': 'outer', 'boldness': 2, 'sensory_tags': ['漆皮光泽']},
        })
        st_out['intimate']['wardrobe']['沈知韫']['equipped']['feet'] = 'WD-FEET-1'
        res_shoes = save_store.resolve_heroine_active_outfit(
            st_out, '沈知韫', root=ROOT, location='徐家主宅', clock={'day': 1, 'time': '12:00'},
        )
        self.assertIn('漆皮红底细高跟', res_shoes['summary_line'])
        self.assertNotIn('露趾拖鞋', res_shoes['summary_line'])

        # Cycling daily outfit MUST clear attire.outfit override so the new pool outfit takes effect
        cycled = ic.cycle_heroine_daily_outfit(st_out, '沈知韫', root=ROOT, location='徐家主宅', clock={'day': 1, 'time': '12:00'})
        self.assertEqual(st_out['intimate']['attire']['沈知韫']['outfit'], 'default')
        res_after = save_store.resolve_heroine_active_outfit(
            st_out, '沈知韫', root=ROOT, location='徐家主宅', clock={'day': 1, 'time': '12:00'},
        )
        self.assertEqual(res_after['base_set']['id'], cycled['outfit']['id'])
        self.assertNotIn('淡紫缎面居家服', res_after['summary_line'])

    def test_post_transgression_dissonance_trigger_and_isolation(self):
        st_idle = _make_state(cast=('沈知韫',))
        self.assertNotIn('post_transgression_dissonance', _build_delta_dict(st_idle, text='喝茶'))

        st_after = _make_state(
            cast=('沈知韫',),
            intimate_extra={'afterglow_window': {'沈知韫': {'turns': 1}, '苏婉青': {'turns': 2}}},
        )
        cue = _build_delta_dict(st_after, text='整理桌面').get('post_transgression_dissonance', '')
        self.assertIn('沈知韫', cue)
        self.assertNotIn('苏婉青', cue)
        self.assertIn('荒谬窒息感', cue)

    def test_layer4_high_depravity_dual_mask_guardrail(self):
        st_early = _make_state(cast=('沈知韫', '苏婉青', '徐念薇'))
        self.assertNotIn('【深渊共犯双面锁】', sc.compile_state_qualitative_brief(st_early, '', root=ROOT))

        panels_late = [
            '[系统宿主] 积分 200 | 经验值 80 | 体力 90 | 魅力 90 | 商业嗅觉 30',
            '[沈知韫] 好感 95 | 堕落 68 | 欲望 60 | 羞耻 30 | 体力 90 | 高潮 0% | 内射 0次 | 怀孕 False | 被动 Lv.4',
            '[苏婉青] 好感 92 | 堕落 55 | 欲望 60 | 羞耻 20 | 体力 90 | 高潮 0% | 内射 0次 | 怀孕 False | 被动 Lv.4',
            '[徐念薇] 好感 90 | 堕落 65 | 欲望 55 | 羞耻 22 | 体力 90 | 高潮 0% | 内射 0次 | 怀孕 False | 被动 Lv.4',
        ]
        st_late = _make_state(cast=('沈知韫', '苏婉青', '徐念薇'), panels=panels_late)
        brief_late = sc.compile_state_qualitative_brief(st_late, '', root=ROOT)
        self.assertIn('病态母性独占', brief_late)
        self.assertIn('戴着婚戒端庄周到', brief_late)
        self.assertIn('清醒共毁的偏执共犯', brief_late)


if __name__ == '__main__':
    unittest.main()
