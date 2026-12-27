import copy
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agy_story_worker as agy_w
import injection_core as ic
import interaction_runtime as ir
import relationship_query as rq
import round_runtime as rr
import save_store
import scene_cluster as scluster
import scale_wager as sw
import story_compiler as sc
import story_progression as sp
import story_service as ss
from scene_chat_dev.tests._workspace_helpers import complete_current_playback


def _load_mod(filename, mod_name):
    spec = importlib.util.spec_from_file_location(mod_name, ROOT / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


opening = _load_mod('存档开局随机盲盒.py', 'phase2_opening')


def _make_isolated_ws():
    td = tempfile.TemporaryDirectory()
    ws = Path(td.name) / 'ws'
    ws.mkdir(parents=True, exist_ok=True)
    for rel in (
        'txt文件', '知识库', 'injection_core.py', 'relationship_query.py',
        'save_store.py', 'round_runtime.py', 'story_progression.py',
        'interaction_runtime.py', 'story_compiler.py', 'story_service.py',
        'scene_cluster.py', 'micro_interaction.py', 'scale_wager.py',
        'voice_director.py', '存档清理器.py', '存档开局随机盲盒.py',
    ):
        src = ROOT / rel
        dst = ws / rel
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns('.story-reading', '__pycache__'))
        elif src.is_file():
            shutil.copy2(src, dst)
    opening.initialize_prologue(ws, 'init-phase2-test')
    return td, ws


def _make_dual_payload(fg_text, settlement_obj):
    return json.dumps({
        'dual_stage_version': 1,
        'foreground_text': fg_text,
        'settlement': settlement_obj,
    }, ensure_ascii=False)


class TestSaveMemoryPhase2(unittest.TestCase):
    def test_01_200_turn_long_session_memory_evolution_simulation(self):
        ms = save_store.default_memory_store()
        pinned_topics = []
        heroine_combos = [
            ['徐志北', '沈知韫'],
            ['徐志北', '苏婉青'],
            ['徐志北', '徐念薇'],
            ['徐志北', '沈知韫', '苏婉青'],
            ['徐志北', '沈知韫', '苏婉青', '徐念薇'],
            ['徐志北'],
        ]
        locs = ['徐家主宅', '公司', '工作室', '市中心顶层公寓', '徐家主宅', '徐家主宅']
        distinct_nouns = [
            '翡翠袖扣', '瑞士密函', '旧油画框', '丝绸领带', '红酒酒渍', '落地窗帘', '暗格钥匙', '加密账册',
            '手写便签', '古董怀表', '银质书签', '真丝围巾', '钢琴琴盖', '阳台雨伞', '黑卡回执', '监控底片',
            '温泉浴袍', '画室松节油', '股东名册', '咖啡滤纸', '夜班车票', '玉石镇纸', '旧日合影', '金边眼镜',
            '备用门禁', '录音笔芯', '香薰蜡烛', '晚礼服裙摆', '合同附件', '体检报告单', '私人邮戳', '天台铁门',
            '书房印章', '手镯内侧', '保险箱密码', '珍珠耳钉', '法式茶壶', '走廊壁灯', '丝绒礼盒', '白瓷茶杯',
            '老宅阁楼', '地下酒窖', '露台藤椅', '钢琴踏板', '衣帽间镜面', '画布背面', '车库遥控', '秘书备忘',
            '海外汇款单', '董事会议纪要', '晚宴座位表', '画展邀请函', '旧日记残页', '暗纹领夹', '丝袜包装', '香槟冰桶',
            '走廊地毯', '书柜夹层', '阳台栏杆', '玄关鞋柜', '卧室台灯', '茶几底座', '玻璃花瓶', '窗台雨痕',
            '西装内袋', '手包拉链', '腕表表扣', '墨水瓶盖', '折扇骨柄', '丝带结扣', '信封火漆', '木质画架',
            '调色盘边', '素描本页', '琴谱夹页', '酒柜锁孔', '门把手纹', '浴镜雾气', '靠枕流苏', '床头闹钟',
            '行李箱贴', '机票存根', '名片背面', '账单明细', '钥匙挂坠', '手机壳内', '耳环扣针', '项链搭扣',
            '手套指尖', '围裙系带',
        ]
        snap_180 = None
        for turn in range(1, 201):
            day = (turn - 1) // 6 + 1
            hour = 8 + ((turn - 1) % 6) * 2
            time_str = f'{hour:02d}:00'
            kb = list(heroine_combos[(turn - 1) % len(heroine_combos)])
            loc = locs[(turn - 1) % len(locs)]
            anchor_ops = []

            # 10 high-value pinned anchors spread across T=1..150
            if turn in (5, 20, 35, 50, 65, 80, 95, 110, 130, 150):
                tkey = f'core.pinned.t{turn}'
                pinned_topics.append(tkey)
                anchor_ops.append({
                    'op': 'add',
                    'kind': 'milestone',
                    'importance': 5,
                    'pinned': True,
                    'topic_key': tkey,
                    'text': f'第{day}天核心里程碑事件T{turn}：与{kb[-1]}达成关键格局转折（不可淘汰）',
                    'known_by': kb,
                    'entities': kb,
                    'keywords': [f'里程碑T{turn}', kb[-1]],
                })

            # 90 semantically distinct regular anchors sharing similar opening prefix (regression against old short-swallows-long)
            if turn <= 180 and turn % 2 == 0:
                idx_n = (turn // 2) - 1
                noun = distinct_nouns[idx_n % len(distinct_nouns)]
                who = kb[-1] if len(kb) > 1 else '徐志北'
                anchor_ops.append({
                    'op': 'add',
                    'kind': 'clue' if idx_n % 2 == 0 else 'promise',
                    'importance': 3 if idx_n % 3 else 4,
                    'topic_key': f'topic.{idx_n}.{noun}',
                    'text': f'{who}在{loc}围绕「{noun}」留下第{turn}轮独立伏笔与具体约定',
                    'known_by': kb,
                    'entities': kb,
                    'keywords': [noun, who],
                    'private_host': (kb == ['徐志北']),
                })

            # Provide chronicle_digest on 70% of batches, and omit on 30% to verify fallback never writes 17-char boilerplate
            ch_batch = save_store.chronicle_archive_batch(ms)
            ch_digest = None
            if ch_batch and (turn % 3 != 0):
                ch_digest = {
                    'public': f'第{day}天阶段纪要T{turn}：多方围绕徐家产业与宅内关系持续角力，留下明确因果脉络。',
                    'views': {
                        '沈知韫': f'沈知韫私密线T{turn}：母子独处暗流加深。',
                        '苏婉青': f'苏婉青私密线T{turn}：公寓私下交锋推进。',
                    },
                }

            era_batch = save_store.era_archive_batch(ms)
            era_digest = None
            if era_batch:
                era_digest = {
                    'public': f'卷级总纲（截止第{day}天T{turn}）：跨多章主线博弈完成阶段升级，三线暗流与家产布局全面铺开。',
                    'views': {
                        '沈知韫': f'沈知韫卷级线T{turn}：从冷淡试探迈向深度依赖与默契。',
                        '徐念薇': f'徐念薇卷级线T{turn}：画室心防持续松动。',
                    },
                }

            ms = save_store.record_memory_turn(
                ms,
                fact=f'第{day}天第{turn}轮在{loc}与{"、".join(kb)}围绕第{turn}号细节展开实质交锋并推动格局前进。',
                anchor_ops=anchor_ops,
                chronicle_digest=ch_digest,
                era_digest=era_digest,
                day=day,
                time_str=time_str,
                location=loc,
                known_by=kb,
                entities=kb,
                day_crossed=(turn % 6 == 1 and turn > 1),
                overnight=(turn % 6 == 1 and turn > 1),
                current_round=turn,
            )

            # Periodically exercise retrieval
            if turn % 25 == 0:
                save_store.retrieve_memory_view(
                    ms,
                    query=f'里程碑T5 翡翠袖扣 第{turn}轮',
                    model_scope=True,
                    cast=['沈知韫', '苏婉青', '徐念薇'],
                    present_actors=['沈知韫', '苏婉青', '徐念薇'],
                    location='徐家主宅',
                    max_chars=3600,
                )

            if turn == 180:
                snap_180 = copy.deepcopy(ms)

        for label, snap in (('T=180', snap_180), ('T=200', ms)):
            active = [a for a in snap['anchors'] if a.get('status') == 'active']
            active_tkeys = {a.get('topic_key') for a in active}
            for pt in pinned_topics:
                self.assertIn(pt, active_tkeys, f'{label}: pinned anchor {pt} evicted!')
            self.assertLessEqual(len(active), save_store.MAX_ACTIVE_ANCHORS)
            self.assertGreaterEqual(len(active), 45, f'{label}: too few active anchors survived ({len(active)})')
            self.assertLessEqual(len(snap['chronicle']), save_store.MAX_CHRONICLE_CHAPTERS)
            for ch in snap['chronicle']:
                pub = str(ch.get('public') or '')
                self.assertNotIn('本阶段多为各自私密片段，无公共大事件', pub, f'{label}: boilerplate placeholder found')
                self.assertNotIn('（本阶段无公共大事件）', pub, f'{label}: empty placeholder found')
            self.assertGreaterEqual(len(snap.get('eras') or []), 1, f'{label}: eras track should be populated')
            self.assertTrue(all(len(str(e.get('public') or '')) >= 20 for e in snap['eras']))

        # 3-heroine scoped retrieval check: eras + shared + private + on-demand host secret
        view_3h = save_store.retrieve_memory_view(
            ms,
            query='卷级总纲 里程碑T5 沈知韫 苏婉青 徐念薇',
            model_scope=True,
            cast=['沈知韫', '苏婉青', '徐念薇'],
            present_actors=['沈知韫', '苏婉青', '徐念薇'],
            location='徐家主宅',
            max_chars=3600,
        )
        self.assertGreaterEqual((view_3h.get('stats') or {}).get('eras', 0), 1, '3-heroine view should track eras')
        self.assertTrue(
            any('卷纲' in s for s in (view_3h.get('shared_scene_memory') or ()))
            or any('卷]' in s for lines in (view_3h.get('actor_private_memory') or {}).values() for s in lines),
            '3-heroine view should recall era summaries into shared/private memory',
        )
        self.assertTrue(view_3h.get('actor_private_memory'), '3-heroine view should preserve actor private lines')

        # Duplicate anchor merge must union known_by rather than overwriting old witnesses, and honor remote_participants
        ms_dup = save_store.default_memory_store()
        ms_dup = save_store.record_memory_turn(
            ms_dup,
            fact='沈知韫与徐志北约定周五复核财报。',
            anchor_ops=[{
                'op': 'add', 'kind': 'promise', 'importance': 4,
                'text': '沈知韫与徐志北约定周五下午在书房复核核心财报明细',
                'known_by': ['徐志北', '沈知韫'],
            }],
            day=1, location='徐家主宅', known_by=['徐志北', '沈知韫'],
        )
        ms_dup = save_store.record_memory_turn(
            ms_dup,
            fact='电话里告知徐念薇此事。',
            anchor_ops=[{
                'op': 'add', 'kind': 'promise', 'importance': 4,
                'text': '沈知韫与徐志北约定周五下午在书房复核核心财报明细',
                'known_by': ['徐志北', '徐念薇'],
            }],
            day=2, location='公司', known_by=['徐志北'], remote_participants=['徐念薇'],
        )
        self.assertEqual(len(ms_dup['anchors']), 1)
        self.assertEqual(set(ms_dup['anchors'][0]['known_by']), {'徐志北', '沈知韫', '徐念薇'})

    def test_02_post_stage1_select_stage2_anchors_and_catalog_index(self):
        td, ws = _make_isolated_ws()
        try:
            st, ms, _ = save_store.load_bundle(ws)
            # Build 45 active anchors; #40 is low importance & old day with unique keyword "翡翠袖扣暗号"
            for i in range(1, 46):
                is_target = (i == 40)
                ms['anchors'].append({
                    'id': f'A-{i}',
                    'kind': 'clue',
                    'status': 'active',
                    'text': '沈知韫曾在老宅递过一枚翡翠袖扣暗号作为联络凭证' if is_target else f'第{i}条常规日常记录与背景观察事项#{i}',
                    'importance': 2 if is_target else (4 if i <= 26 else 3),
                    'day': 1 if is_target else (2 + i // 5),
                    'known_by': ['徐志北', '沈知韫'],
                    'entities': ['徐志北', '沈知韫'],
                    'topic_key': f'pool.item.{i}',
                    'keywords': ['翡翠袖扣暗号'] if is_target else [f'日常{i}'],
                    'pinned': False,
                    'last_recalled_round': 0,
                })
            ms['next_anchor_seq'] = 46
            ms = save_store.normalize_memory_store(ms)

            mem_view_s2 = save_store.retrieve_memory_view(
                ms,
                query='今晚喝茶聊聊天',
                model_scope=False,
                cast=['沈知韫'],
                present_actors=['沈知韫'],
                location='徐家主宅',
                max_chars=3600,
            )
            pre_ids = {a['id'] for a in mem_view_s2['active_anchors_index']}
            self.assertEqual(len(pre_ids), 24)
            self.assertNotIn('A-40', pre_ids, 'A-40 should initially be outside Top 24 before Stage 1 prose')
            self.assertEqual(len(mem_view_s2['active_anchors_catalog']), 21)

            spec = sc.build_settlement_spec(
                ws, st, {}, '今晚喝茶聊聊天', {'option_id': 'A'}, None, None,
                {'kind': 'action', 'total': 3}, st.get('runtime') or {}, '',
                {'kind': 'action', 'conditions_required': True, 'category_policy': {'mode': 'fixed_option', 'required_category': 'A'}},
                {}, {}, memory_view=mem_view_s2,
            )
            # Static Stage 2 system prompt headroom must stay strictly < 10,600 chars!
            self.assertLess(len(spec['system_prompt']), 10600)

            spec['anchor_pool'] = list(ms['anchors'])
            spec['anchor_select_params'] = {
                'cast': ['沈知韫'],
                'present_actors': ['沈知韫'],
                'query': '今晚喝茶聊聊天',
                'body_context': False,
                'max_count': 24,
            }
            res_ref = agy_w.refresh_settlement_anchors_post_stage1(
                spec,
                '[D:沈知韫] 你袖口上那枚翡翠袖扣暗号，我还一直留着呢。',
            )
            self.assertTrue(res_ref['refreshed'])
            self.assertEqual(res_ref['selected_count'], 24)
            self.assertEqual(res_ref['catalog_count'], 21)

            active_lines = spec['user_context']['memory_store_context']['active_anchors']
            catalog_items = spec['user_context']['memory_store_context']['anchor_catalog_index']
            self.assertTrue(any(ln.startswith('A-40|') for ln in active_lines), 'A-40 must enter Top 24 post-Stage-1')
            self.assertFalse(any(isinstance(c, dict) and c.get('id') == 'A-40' for c in catalog_items), 'A-40 must not duplicate in catalog')
            self.assertEqual(len(catalog_items), 21)
        finally:
            td.cleanup()

    def test_03_p07_layered_consistency_deterministic_anchors_and_retry_cap(self):
        td, ws = _make_isolated_ws()
        try:
            svc = ss.StoryService(ws)
            svc.start()
            # Ensure Shen Zhiyun is at Xu Mansion with protagonist & give host an item + intel for test scenarios
            with svc.store._locked():
                files = svc.store._files()
                st, ly, _ = save_store.load_bundle(ws, files)
                st['presence']['徐志北']['location'] = '徐家主宅'
                st['presence']['沈知韫']['location'] = '徐家主宅'
                st['presence']['苏婉青']['location'] = '市中心顶层公寓'
                st['presence']['徐念薇']['location'] = '工作室'
                st['panels']['系统宿主']['体力'] = 100
                st['panels']['系统宿主']['商业嗅觉'] = 70
                st['panels']['沈知韫']['好感'] = 80
                st['panels']['沈知韫']['羞耻'] = 25
                st['panels']['沈知韫']['堕落'] = 29
                st['panels']['沈知韫']['欲望'] = 80
                st['intimate']['scene_active'] = True
                st['intimate']['privacy'] = 'locked_private'
                st['intimate']['sub_location'] = '二楼主卧'
                st['intimate']['room_confirmed'] = True
                st['intimate']['present_actors'] = ['沈知韫']
                st['intimate']['sub_location'] = '二楼主卧'
                st['intimate']['present_actors'] = ['沈知韫']
                st['intel']['held'] = ['INTEL-001']
                st['items']['active'].append({
                    'id': 'ITEM-901', 'name': '真丝披肩', 'category': 'daily',
                    'usage_mode': 'gift', 'quantity': 1, 'desc': '素色真丝披肩', 'system_effect': '',
                })
                after = dict(files)
                after.update(save_store.render_bundle_bytes(st, ly))
                svc.store._commit_files(after)

            # Scenario A: Deterministic pinned anchors (intel_used + depravity cap unlock) with empty Stage 2 anchor_ops
            complete_current_playback(svc)
            files_a = svc.store._files()
            rev_a = rr._revision(files_a)
            epoch_a = svc._save_epoch()
            cur_seg_a = ir.segment(ws, files_a)
            create_a = sp.create(svc, {
                'request_id': 'p07-det-1',
                'base_revision': rev_a,
                'save_epoch': epoch_a,
                'entry_mode': ir.MODE,
                'action': '拿出深圳走账的暗账底牌摊开在她面前',
                'selection': {'segment_id': cur_seg_a['id'], 'option_id': 'CUSTOM'},
            }, bypass_cluster=True)
            claim_a = svc.claim({'runner': 'agy', 'lease_seconds': 60})
            key_a = claim_a['task']['request_id']
            lease_a = claim_a['task']['lease']
            mat_a = svc.material(key_a, {'lease': lease_a, 'chat_id': 'c1', 'participant_id': 'p1'})
            fg_a = (
                '[N] 你将深圳走账的暗账底牌摊开在沈知韫面前。\n'
                '[D:沈知韫] 你竟然连深圳走账的事都查到了……是我小看你了。\n'
                '[N] 她眼底微震，主动伸手扣住你的手腕，靠进你怀里低声说愿意听你安排。\n'
                '[DECISION]\nprompt: 接下来你打算？\nA: 稳住局势继续谈条件。\nB: 轻抚她的肩背安抚情绪。\nC: 趁势步步紧逼试探底线。'
            )
            cur_clk_a = (save_store.load_bundle(ws, files_a)[0].get('runtime') or {}).get('clock') or {'day': 1, 'time': '08:00'}
            clk_a_next = sp._clock_after_minutes(cur_clk_a, 20)
            settle_a = {
                'operation': '',
                'handoff': '',
                'checks': {'intent': '玩家出示底牌', 'knowledge': '仅当事二人知晓', 'action': '亮牌施压', 'pace': '推进核心转折'},
                'resolution': {
                    'category': 'C',
                    'basis': '正面摊牌并推进深层关系',
                    'clock': {'day': clk_a_next['day'], 'time': clk_a_next['time'], 'basis': '交锋约二十分钟'},
                    'events': [{
                        'group': 'depravity_events',
                        'target': '沈知韫',
                        'tags': ['主动破锁_30阶梯'],
                        'evidence': '主动伸手扣住你的手腕，靠进你怀里低声说愿意听你安排',
                    }],
                    'intel_used': {
                        'id': 'INTEL-001',
                        'target': '沈知韫',
                        'evidence': '你将深圳走账的暗账底牌摊开在沈知韫面前',
                    },
                    'memory': {'fact': '徐志北亮出深圳走账底牌，沈知韫防线动摇。', 'anchor_ops': [], 'chronicle_digest': ''},
                    'conditions': {'intensity': 'C', 'effective_progress': True, 'scene': '徐家主宅', 'npc': '沈知韫', 'action_changed': True, 'stress_signals': 0, 'breakout_triggered': []},
                    'sleep': {'kind': 'none', 'start': '', 'evidence': ''},
                    'task': '',
                    'items': [],
                },
                'quality_flags': [],
            }
            audit_a = {
                'api': 'agy_local_worker', 'chat_id': 'c1', 'participant_id': 'p1',
                'tools': [],
                'snapshot_message_timestamp': 1001,
                'outcome': {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 1001}},
                'delivery': {
                    'id': mat_a['delivery']['id'],
                    'input_sha256': mat_a['delivery']['input_sha256'],
                    'zone0_sha256': mat_a['delivery']['zone0_sha256'],
                    'zone1_sha256': mat_a['delivery']['zone1_sha256'],
                    'user_message_timestamp': 1000,
                },
            }
            res_a = svc.result(key_a, {'lease': lease_a, 'text': _make_dual_payload(fg_a, settle_a), 'conversation_audit': audit_a, 'allow_settlement_retry': True})
            self.assertEqual(res_a['task']['status'], 'committed')
            _, ms_a, _ = save_store.load_bundle(ws)
            pinned_tkeys = {a.get('topic_key') for a in ms_a['anchors'] if a.get('pinned')}
            self.assertIn('intel.used.INTEL-001', pinned_tkeys)

            # Scenario B & C: Core over-tier rejection with conflicting fact triggers AT MOST 1 retry, then Layer A strips & commits
            complete_current_playback(svc)
            files_b = svc.store._files()
            rev_b = rr._revision(files_b)
            epoch_b = svc._save_epoch()
            cur_seg_b = ir.segment(ws, files_b)
            sp.create(svc, {
                'request_id': 'p07-conflict-1',
                'base_revision': rev_b,
                'save_epoch': epoch_b,
                'entry_mode': ir.MODE,
                'action': '把真丝披肩递给沈知韫',
                'operation': {'code': 'transfer_item', 'item_id': 'ITEM-901', 'recipient': '沈知韫'},
                'selection': {'segment_id': cur_seg_b['id'], 'option_id': 'CUSTOM'},
            }, bypass_cluster=True)
            claim_b = svc.claim({'runner': 'agy', 'lease_seconds': 60})
            key_b = claim_b['task']['request_id']
            lease_b = claim_b['task']['lease']
            mat_b = svc.material(key_b, {'lease': lease_b, 'chat_id': 'c1', 'participant_id': 'p1'})
            fg_b = (
                '[N] 你把真丝披肩递过去，沈知韫却抬手将礼盒轻轻推回桌沿。\n'
                '[D:沈知韫] 这件真丝披肩我不要，你拿回去吧。\n'
                '[DECISION]\nprompt: 你怎么看？\nA: 顺势收起披肩不再勉强。\nB: 换个轻松话题继续聊。\nC: 追问她为何拒收这份心意。'
            )
            cur_clk_b = (save_store.load_bundle(ws, files_b)[0].get('runtime') or {}).get('clock') or {'day': 1, 'time': '09:00'}
            clk_b_next = sp._clock_after_minutes(cur_clk_b, 15)
            settle_b_bad = {
                'operation': {'code': 'transfer_item', 'item_id': 'ITEM-901', 'recipient': '沈知韫'},
                'handoff': '',
                'checks': {'intent': '赠礼试探', 'knowledge': '在场二人知情', 'action': '赠予真丝披肩', 'pace': '常规节奏'},
                'resolution': {
                    'category': 'A',
                    'basis': '常规赠礼互动',
                    'clock': {'day': clk_b_next['day'], 'time': clk_b_next['time'], 'basis': '交谈十五分钟'},
                    'events': [],
                    'scene_state': {'gift_rejected': True},
                    'memory': {
                        'fact': '沈知韫欣然收下了徐志北送的真丝披肩并贴身戴上。',
                        'anchor_ops': [{
                            'op': 'add', 'kind': 'milestone', 'importance': 4,
                            'text': '沈知韫收下了徐志北送的真丝披肩',
                            'known_by': ['徐志北', '沈知韫'],
                        }],
                        'chronicle_digest': '',
                    },
                    'conditions': {'intensity': 'A', 'effective_progress': False, 'scene': '徐家主宅', 'npc': '沈知韫', 'action_changed': True, 'stress_signals': 0, 'breakout_triggered': []},
                    'sleep': {'kind': 'none', 'start': '', 'evidence': ''},
                    'task': '',
                    'items': [],
                },
                'quality_flags': [],
            }
            audit_b = {
                'api': 'agy_local_worker', 'chat_id': 'c1', 'participant_id': 'p1',
                'tools': [],
                'snapshot_message_timestamp': 2001,
                'outcome': {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 2000, 'assistant': {'messageTimestamp': 2001}},
                'delivery': {
                    'id': mat_b['delivery']['id'],
                    'input_sha256': mat_b['delivery']['input_sha256'],
                    'zone0_sha256': mat_b['delivery']['zone0_sha256'],
                    'zone1_sha256': mat_b['delivery']['zone1_sha256'],
                    'user_message_timestamp': 2000,
                },
            }
            # Attempt 1: MUST trigger retryable_settlement due to [memory_state_conflict]
            res_b1 = svc.result(key_b, {'lease': lease_b, 'text': _make_dual_payload(fg_b, settle_b_bad), 'conversation_audit': audit_b, 'allow_settlement_retry': True})
            self.assertTrue(res_b1.get('retryable_settlement'))
            self.assertIn('[memory_state_conflict]', res_b1.get('error', ''))
            # Attempt 2 with STILL-conflicting payload: MUST NOT loop; Layer A strips conflicting anchor & fact and commits!
            res_b2 = svc.result(key_b, {'lease': lease_b, 'text': _make_dual_payload(fg_b, settle_b_bad), 'conversation_audit': audit_b, 'allow_settlement_retry': True})
            self.assertFalse(res_b2.get('retryable_settlement'))
            self.assertEqual(res_b2['task']['status'], 'committed')
            _, ms_b, _ = save_store.load_bundle(ws)
            self.assertFalse(
                any('收下了徐志北送的真丝披肩' in str(a.get('text') or '') for a in ms_b['anchors']),
                'Conflicting anchor_op for rejected gift must be stripped by Layer A',
            )
            self.assertFalse(
                any('欣然收下了' in str(f or '') for f in ((ms_b.get('pending_buffer') or {}).get('facts') or [])),
                'Conflicting fact for rejected gift must not be persisted after retry cap',
            )
        finally:
            td.cleanup()

    def test_04_single_record_memory_turn_cluster_budget_guardrail_and_idempotent_pop(self):
        td, ws = _make_isolated_ws()
        try:
            svc = ss.StoryService(ws)
            svc.start()
            # 1) Unified single record_memory_turn with 4 wardrobe followup anchors + main fact -> 1 pending_buffer entry & all 4 anchor_ids backfilled
            with svc.store._locked():
                files = svc.store._files()
                st, ly, _ = save_store.load_bundle(ws, files)
                st['presence']['徐志北']['location'] = '徐家主宅'
                st['presence']['沈知韫']['location'] = '徐家主宅'
                st['presence']['苏婉青']['location'] = '徐家主宅'
                st['intimate']['present_actors'] = ['沈知韫', '苏婉青']
                st['intimate']['wardrobe']['沈知韫']['owned'] = [{
                    'id': 'W-01', 'name': '暗纹蕾丝内衬', 'source': 'gift', 'worn_count': 1,
                    'wardrobe': {'slot': 'bra', 'occupies': ['bra'], 'boldness': 3, 'traits': ['lace']},
                }]
                st['intimate']['wardrobe']['沈知韫']['equipped']['bra'] = 'W-01'
                st['intimate']['wardrobe']['苏婉青']['owned'] = [{
                    'id': 'W-02', 'name': '真丝吊带睡裙', 'source': 'gift', 'worn_count': 1,
                    'wardrobe': {'slot': 'outer', 'occupies': ['outer'], 'boldness': 3, 'traits': ['silk']},
                }]
                st['intimate']['wardrobe']['苏婉青']['equipped']['outer'] = 'W-02'
                after = dict(files)
                after.update(save_store.render_bundle_bytes(st, ly))
                svc.store._commit_files(after)

            eng = rr._engine(ws, ws)
            st_u, ms_u, _ = save_store.load_bundle(ws)
            msgs_u = [
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '这件暗纹蕾丝内衬的肩带有点长。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '下次独处再穿给你看。'},
                {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '真丝吊带睡裙的裙摆太长了，不太方便。'},
                {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '今晚再换给你看。'},
            ]
            w_ops, w_bf = eng.settle_wardrobe_followups(
                st_u, ms_u,
                messages=msgs_u, player_input='看看她们穿得合不合身',
                present_actors=['沈知韫', '苏婉青'], location='徐家主宅',
                clock={'day': 1, 'time': '20:00'}, current_round=2,
                defer_anchor_ops=True,
            )
            self.assertGreaterEqual(len(w_ops), 4, f'Expected >=4 wardrobe ops, got {len(w_ops)}')
            main_op = [{'op': 'add', 'kind': 'clue', 'importance': 3, 'text': '主结算附带一条观察线索', 'known_by': ['徐志北', '沈知韫', '苏婉青']}]
            ms_one = save_store.record_memory_turn(
                ms_u,
                fact='今晚询问了两位女主的衣饰贴合感并约定下次独处复穿。',
                anchor_ops=main_op + w_ops,
                day=1, time_str='20:00', location='徐家主宅',
                known_by=['徐志北', '沈知韫', '苏婉青'],
                entities=['徐志北', '沈知韫', '苏婉青'],
                max_anchor_ops=len(main_op) + len(w_ops),
                current_round=2,
            )
            w_bf(ms_one)
            self.assertEqual(len(ms_one['pending_buffer']['facts']), 1, 'Single record_memory_turn must NOT fragment pending_buffer')
            w1 = eng.find_wardrobe_owned_item(st_u, '沈知韫', 'W-01')
            w2 = eng.find_wardrobe_owned_item(st_u, '苏婉青', 'W-02')
            self.assertTrue(w1['followup']['preference']['anchor_id'].startswith('A-'))
            self.assertTrue(w1['followup']['arrangement']['anchor_id'].startswith('A-'))
            self.assertTrue(w2['followup']['preference']['anchor_id'].startswith('A-'))
            self.assertTrue(w2['followup']['arrangement']['anchor_id'].startswith('A-'))

            # 2) Cluster memory budget in build_settlement_spec + sp.resolution
            spec_c4 = sc.build_settlement_spec(
                ws, st_u, {}, '连拍测试', {'option_id': 'A'}, None, None,
                {'kind': 'action', 'total': 12}, st_u.get('runtime') or {}, '',
                {'kind': 'action', 'conditions_required': True, 'category_policy': {'mode': 'custom', 'required_category': None}},
                {}, {}, cluster_beat_count=4,
            )
            cb_budget = spec_c4['user_context'].get('cluster_memory_budget')
            self.assertIsInstance(cb_budget, dict)
            self.assertEqual(cb_budget['fact_max_chars'], 340)
            self.assertEqual(cb_budget['anchor_ops_max'], 5)

            # 3) Cluster Stage-1 beat full guardrail_check catches secret leak / kinship inversion immediately
            complete_current_playback(svc)
            files_c = svc.store._files()
            rev_c = rr._revision(files_c)
            epoch_c = svc._save_epoch()
            cur_seg_c = ir.segment(ws, files_c)
            # Add 徐念薇 to scene to test kinship inversion + secret leak guard
            with svc.store._locked():
                st_g, ly_g, _ = save_store.load_bundle(ws, files_c)
                st_g['presence']['徐念薇']['location'] = '徐家主宅'
                after_g = dict(files_c)
                after_g.update(save_store.render_bundle_bytes(st_g, ly_g))
                svc.store._commit_files(after_g)
            files_c = svc.store._files()
            rev_c = rr._revision(files_c)
            epoch_c = svc._save_epoch()
            sp.create(svc, {
                'request_id': 'cl-guard-bad',
                'base_revision': rev_c,
                'save_epoch': epoch_c,
                'entry_mode': ir.MODE,
                'action': '跟二姐聊几句家常',
                'selection': {'segment_id': cur_seg_c['id'], 'option_id': 'CUSTOM'},
            })
            claim_c = svc.claim({'runner': 'agy', 'lease_seconds': 60})
            key_c = claim_c['task']['request_id']
            lease_c = claim_c['task']['lease']
            mat_c = svc.material(key_c, {'lease': lease_c, 'chat_id': 'c1', 'participant_id': 'p1'})
            bad_cl_res = svc.result(key_c, {
                'lease': lease_c,
                'cluster_stage1_only': True,
                'foreground_text': '[N] 看着眼前这位妹妹徐念薇，你随口打了个招呼。\n[D:徐念薇] 嗯，回来了。',
                'foreground_messages': [
                    {'kind': 'narration', 'speaker': '', 'text': '看着眼前这位妹妹徐念薇，你随口打了个招呼。'},
                    {'kind': 'dialogue', 'speaker': '徐念薇', 'text': '嗯，回来了。'},
                ],
                'decision': {'prompt': '继续？', 'options': [{'id': 'A', 'text': '聊天'}, {'id': 'B', 'text': '喝茶'}, {'id': 'C', 'text': '上楼'}]},
                'conversation_audit': {
                    'api': 'agy_local_worker', 'chat_id': 'c1', 'participant_id': 'p1', 'tools': [], 'snapshot_message_timestamp': 3001,
                    'outcome': {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 3000, 'assistant': {'messageTimestamp': 3001}},
                    'delivery': {
                        'id': mat_c['delivery']['id'],
                        'input_sha256': mat_c['delivery']['input_sha256'],
                        'zone0_sha256': mat_c['delivery']['zone0_sha256'],
                        'zone1_sha256': mat_c['delivery']['zone1_sha256'],
                        'user_message_timestamp': 3000,
                    },
                },
            })
            self.assertEqual(bad_cl_res['task']['status'], 'failed')
            self.assertFalse(scluster.has_pending_beats(ws, epoch_c))

            # 4) Idempotent cluster_pop + wager tickets cleared
            scluster.append_beat(
                ws, save_epoch=epoch_c, base_revision=rev_c, location='徐家主宅', cast=['沈知韫'],
                last_committed_sequence=1, request_id='b1', player_input='第一拍',
                selection={'segment_id': cur_seg_c['id'], 'option_id': 'A'}, provisional_cost=3, provisional_vigor=0,
                foreground_text='[N] 第一拍。', messages=[{'kind': 'narration', 'speaker': '', 'text': '第一拍。'}],
                decision={'prompt': '选？', 'options': [{'id': 'A', 'text': '1'}, {'id': 'B', 'text': '2'}, {'id': 'C', 'text': '3'}]},
            )
            scluster.append_beat(
                ws, save_epoch=epoch_c, base_revision=rev_c, location='徐家主宅', cast=['沈知韫'],
                last_committed_sequence=1, request_id='b2', player_input='第二拍',
                selection={'segment_id': cur_seg_c['id'], 'option_id': 'A'}, provisional_cost=3, provisional_vigor=0,
                foreground_text='[N] 第二拍。', messages=[{'kind': 'narration', 'speaker': '', 'text': '第二拍。'}],
                decision={'prompt': '选？', 'options': [{'id': 'A', 'text': '1'}, {'id': 'B', 'text': '2'}, {'id': 'C', 'text': '3'}]},
            )
            sw_path = ws / sw.WAGER_TICKETS_REL
            sw_path.parent.mkdir(parents=True, exist_ok=True)
            sw_path.write_text(json.dumps({'version': 1, 'save_epoch': epoch_c, 'tickets': [{'id': 'W-1'}]}), encoding='utf-8')

            pop1 = svc.undo_last_turn({'save_epoch': epoch_c, 'confirm': 'undo_last_turn', 'request_id': 'pop-idem-1'})
            self.assertEqual(pop1['mode'], 'cluster_pop')
            self.assertFalse(pop1['replayed'])
            self.assertEqual(len(scluster.load_cluster(ws, save_epoch=epoch_c)['beats']), 1)
            self.assertFalse(sw_path.exists(), 'cluster_pop must clear pending wager tickets')

            pop2 = svc.undo_last_turn({'save_epoch': epoch_c, 'confirm': 'undo_last_turn', 'request_id': 'pop-idem-1'})
            self.assertTrue(pop2['replayed'])
            self.assertEqual(len(scluster.load_cluster(ws, save_epoch=epoch_c)['beats']), 1, 'Duplicate pop req_id must NOT pop Beat 1')
        finally:
            td.cleanup()

    def test_05_offstage_guards_echo_secrets_truncation_receipts_wardrobe_and_rebuild(self):
        td, ws = _make_isolated_ws()
        try:
            # 1) Offstage attire_updates / trace_adds blocked & 1v1 hall locked_private downgraded without door-lock prose
            st_int, _, _ = save_store.load_bundle(ws)
            st_int['intimate']['sub_location'] = '一楼客厅'
            st_int['intimate']['privacy'] = 'open_public'
            st_int['intimate']['present_actors'] = ['沈知韫']
            ic.advance_intimate_state(
                st_int, {},
                scene_state={
                    'privacy': 'locked_private',
                    'attire_updates': {'苏婉青': {'state': 'half_undressed'}},
                    'trace_adds': {'苏婉青': [{'kind': '吻痕', 'desc': '颈侧吻痕', 'turns': 3, 'visible': True}]},
                },
                active_cast=['沈知韫'],
                building_cast=['沈知韫'],
                prose_text='一楼客厅里，沈知韫端起茶杯抿了一口，目光平静。',
            )
            self.assertEqual(st_int['intimate']['attire']['苏婉青']['state'], 'neat')
            self.assertEqual(st_int['intimate']['traces']['苏婉青'], [])
            self.assertEqual(st_int['intimate']['privacy'], 'semi_open')

            # 2) Unmentioned npc_moves / npc_arrivals filtered out by _validate_scene_state
            ss_unmentioned = rr._validate_scene_state(
                {'npc_moves': {'徐念薇': {'location': '大学', 'reason': '上课'}}, 'npc_arrivals': {'苏婉青': {'eta_min': 20, 'reason': '回宅'}}},
                active_cast=['沈知韫'],
                prose_text='沈知韫在书房低头签字。',
                player_input='递过茶杯',
            )
            self.assertIsNone(ss_unmentioned)
            ss_mentioned = rr._validate_scene_state(
                {'npc_moves': {'徐念薇': {'location': '大学', 'reason': '上课'}}},
                active_cast=['沈知韫'],
                prose_text='沈知韫顺口提起二姐今天去了学校上课。',
                player_input='问起二姐行踪',
            )
            self.assertIn('徐念薇', (ss_mentioned or {}).get('npc_moves', {}))

            # 3) _sanitize_director_echo blocks un-unlocked INTEL-001, SECRET-XNW-PAINTING, and PHYS_RESULT
            echo_raw = {
                'new_thread': {'who': ['沈知韫'], 'topic': '暗查深圳走账漏洞', 'tension': 'hard'},
                'mind_updates': {
                    '徐念薇': {'mood': '想起画室蒙布旧画心口发紧', 'preoccupation': '确认验孕阳性后的焦虑'},
                    '沈知韫': {'mood': '今晚神思略显疲惫'},
                },
            }
            san_locked = sp._sanitize_director_echo(echo_raw, {}, {}, True, secrets_unlocked=())
            self.assertNotIn('new_thread', san_locked or {})
            self.assertNotIn('徐念薇', (san_locked or {}).get('mind_updates', {}))
            self.assertIn('沈知韫', (san_locked or {}).get('mind_updates', {}))
            san_open = sp._sanitize_director_echo(echo_raw, {}, {}, True, secrets_unlocked=('INTEL-001', 'SECRET-XNW-PAINTING'))
            self.assertIn('new_thread', san_open or {})
            self.assertIn('mood', (san_open or {}).get('mind_updates', {}).get('徐念薇', {}))
            self.assertNotIn('preoccupation', (san_open or {}).get('mind_updates', {}).get('徐念薇', {}))

            # 4) Gemini MAX_TOKENS & Anthropic max_tokens truncation + thinking stepdown + extra_body stripping
            seen_bodies = []

            def _mock_gemini_trunc(endpoint, method='POST', body=None, headers=None, timeout=30):
                seen_bodies.append(copy.deepcopy(body))
                return {'candidates': [{'finishReason': 'MAX_TOKENS', 'content': {'parts': [{'text': '{"resolution":{"category":"A"'}]}}]}

            with patch.object(agy_w, '_http_json', side_effect=_mock_gemini_trunc):
                with self.assertRaises(RuntimeError) as ctx_g:
                    agy_w.call_settlement_api(
                        {'protocol': 'gemini', 'base_url': 'https://example.test/v1beta', 'api_key': 'k', 'model_id': 'gemini-2.5-pro',
                         'extra_body': {'generationConfig': {'thinkingConfig': {'thinkingBudget': 4096}}}},
                        'sys', 'usr', enable_thinking=False, max_tokens_override=4096,
                    )
            self.assertIn('max_tokens=4096', str(ctx_g.exception))
            self.assertEqual(seen_bodies[-1]['generationConfig'].get('thinkingConfig'), {'thinkingBudget': 0})
            eff_th, _, stepped = agy_w.resolve_settlement_retry_strategy('auto', 2, str(ctx_g.exception), base_max_tokens=4096, model_id='gemini-2.5-pro', protocol='gemini')
            self.assertFalse(eff_th)
            self.assertTrue(stepped)

            def _mock_anth_trunc(endpoint, method='POST', body=None, headers=None, timeout=30):
                seen_bodies.append(copy.deepcopy(body))
                return {'stop_reason': 'max_tokens', 'content': [{'type': 'text', 'text': '{"operation":""'}]}

            with patch.object(agy_w, '_http_json', side_effect=_mock_anth_trunc):
                with self.assertRaises(RuntimeError) as ctx_a:
                    agy_w.call_settlement_api(
                        {'protocol': 'anthropic', 'base_url': 'https://example.test', 'api_key': 'k', 'model_id': 'claude-3-7',
                         'extra_body': {'thinking': {'type': 'enabled', 'budget_tokens': 2048}, 'metadata': {'a': 1}}},
                        'sys', 'usr', enable_thinking=False, max_tokens_override=4096,
                    )
            self.assertIn('max_tokens=4096', str(ctx_a.exception))
            self.assertNotIn('thinking', seen_bodies[-1])
            self.assertEqual(seen_bodies[-1].get('metadata'), {'a': 1})

            # 5) delete_dynamic_shop_item prunes receipts strictly by state_version (not alphabetical keys)
            svc = ss.StoryService(ws)
            svc.start()
            complete_current_playback(svc)
            with svc.store._locked():
                files = svc.store._files()
                st, ly, _ = save_store.load_bundle(ws, files)
                st['shop']['dynamic_catalog'].append({
                    'id': 'DYN-999', 'name': '测试动态奇物', 'grade': 'T1', 'category': 'daily',
                    'usage_mode': 'gift', 'price': 10, 'pack_qty': 1, 'desc': '测试', 'system_effect': '',
                })
                ledger = svc.store._ledger()
                receipts = {}
                for idx in range(1, 6):
                    receipts[f'zzz-old-{idx}'] = {'payload_hash': 'h', 'receipt': {'state_version': idx}}
                for idx in range(6, 126):
                    receipts[f'aaa-new-{idx:03d}'] = {'payload_hash': 'h', 'receipt': {'state_version': idx}}
                ledger['receipts'] = receipts
                ledger['sequence'] = 125
                after = dict(files)
                after.update(save_store.render_bundle_bytes(st, ly))
                after[rr.META] = rr._json(ledger)
                svc.store._commit_files(after)
            files_d = svc.store._files()
            sp.delete_dynamic_shop_item(
                svc, 'DYN-999',
                save_epoch=svc._save_epoch(),
                base_revision=rr._revision(files_d),
                request_id='del-dyn-999',
            )
            ledger_after = svc.store._ledger()
            self.assertEqual(len(ledger_after['receipts']), 120)
            for idx in range(1, 6):
                self.assertNotIn(f'zzz-old-{idx}', ledger_after['receipts'])
            self.assertIn('del-dyn-999', ledger_after['receipts'])

            # 6) wardrobe_equip_direct sets protagonist_knows_worn=True so build_user_delta emits wardrobe_just_equipped
            with svc.store._locked():
                files = svc.store._files()
                st, ly, _ = save_store.load_bundle(ws, files)
                st['presence']['徐志北']['location'] = '徐家主宅'
                st['presence']['沈知韫']['location'] = '徐家主宅'
                st['panels']['沈知韫']['好感'] = 90
                st['panels']['沈知韫']['羞耻'] = 10
                st['panels']['沈知韫']['堕落'] = 60
                st['intimate']['privacy'] = 'locked_private'
                st['intimate']['sub_location'] = '二楼主卧'
                st['intimate']['room_confirmed'] = True
                st['intimate']['present_actors'] = ['沈知韫']
                st['intimate']['wardrobe']['沈知韫']['owned'].append({
                    'id': 'W-HIDE-1', 'name': '暗扣隐形丝带', 'source': 'gift', 'worn_count': 1,
                    'wardrobe': {'slot': 'panties', 'occupies': ['panties'], 'boldness': 3, 'traits': ['concealable']},
                    'followup': {
                        'arrangement': {
                            'quote': '下次独处我就穿给你看',
                            'context': 'private',
                            'explicit_rewear': True,
                            'known_by': ['徐志北', '沈知韫'],
                            'day': 1,
                            'round': 1,
                            'location': '徐家主宅',
                            'anchor_id': '',
                            'interrupted': False,
                        },
                    },
                })
                after = dict(files)
                after.update(save_store.render_bundle_bytes(st, ly))
                svc.store._commit_files(after)
            files_w = svc.store._files()
            sp.wardrobe_equip_direct(svc, {
                'request_id': 'wd-direct-1',
                'save_epoch': svc._save_epoch(),
                'base_revision': rr._revision(files_w),
                'heroine': '沈知韫',
                'item_id': 'W-HIDE-1',
            })
            st_w, _, _ = save_store.load_bundle(ws)
            w_obj = ic.find_wardrobe_owned_item(st_w, '沈知韫', 'W-HIDE-1')
            self.assertTrue((w_obj.get('followup') or {}).get('reveal', {}).get('protagonist_knows_worn'))
            delta_w = json.loads(sc.build_user_delta(
                ws, {**st_w, 'cast': ['沈知韫'], 'location': '徐家主宅'}, {'text': '', 'sources': []}, [], [], '看一眼她', None, None, None, {'kind': 'action', 'total': 3},
                st_w.get('runtime') or {}, '', include_full_anchor=True, mode='dual_stream_v2',
                phone_bridge=['【微信】测试私密消息'],
            ))
            self.assertTrue(delta_w.get('wardrobe_just_equipped'), 'Concealable item equipped directly must appear in wardrobe_just_equipped')
            self.assertIn('暗扣隐形丝带', str(delta_w['wardrobe_just_equipped']))
            self.assertIsInstance(delta_w.get('phone_bridge'), dict)
            self.assertIn('rule', delta_w['phone_bridge'])

            # 6b) acquire_intel zero-turn endpoint writes deterministic pinned anchor into memory_store.json
            with svc.store._locked():
                files_i = svc.store._files()
                st_i, ms_i, _ = save_store.load_bundle(ws, files_i)
                st_i['panels']['系统宿主']['商业嗅觉'] = 70
                st_i.setdefault('mechanics', {}).setdefault('host_opportunities', {}).setdefault('intel', {})['INTEL-001'] = 1
                after_i = dict(files_i)
                after_i.update(save_store.render_bundle_bytes(st_i, ms_i))
                svc.store._commit_files(after_i)
            files_i2 = svc.store._files()
            sp.acquire_intel(svc, {
                'request_id': 'acq-intel-1',
                'save_epoch': svc._save_epoch(),
                'base_revision': rr._revision(files_i2),
                'intel_id': 'INTEL-001',
            })
            _, ms_i_after, _ = save_store.load_bundle(ws)
            self.assertTrue(
                any(a.get('topic_key') == 'intel.held.INTEL-001' and a.get('pinned') for a in ms_i_after['anchors']),
                'acquire_intel must write deterministic pinned host anchor into memory_store',
            )

            # 7) concierge_service 3-way sanitizer + dynamic compile_relationships
            e_clear = sc._sanitize_milestone_echo_for_stage1('concierge_service', '黑卡私享调度：已在「徐家主宅」安排黑卡清场掩护（-30积分）')
            e_clean = sc._sanitize_milestone_echo_for_stage1('concierge_service', '黑卡私享调度：已为 沈知韫 送达黑卡遮瑕与替换礼盒，清理 2 处可见痕印并恢复衣冠端庄（-20积分）')
            e_parcel = sc._sanitize_milestone_echo_for_stage1('concierge_service', '黑卡私享调度：已暗递黑卡丝绒礼盒至 苏婉青 处，预约下次换装穿戴「真丝睡裙」（-20积分）')
            self.assertEqual(len({e_clear, e_clean, e_parcel}), 3)
            for txt_e in (e_clear, e_clean, e_parcel):
                for bad in ('积分', '黑卡私享', '商城'):
                    self.assertNotIn(bad, txt_e)

            rels_dyn = sc.compile_relationships(ws, ['苏婉青', '徐承邺'], unlocked_secrets=('INTEL-002', 'K01_EXPOSED_XCY'))
            self.assertTrue(any('INTEL-002' in b for b in rels_dyn['beliefs'].get('苏婉青', [])))
            self.assertTrue(any('警觉' in b or '不再是绝对秘密' in b for b in rels_dyn['beliefs'].get('徐承邺', [])))

            # 8) load_bundle auto-rebuilds corrupted 存档/近期演播.json from .round-runtime/interaction/*.json
            inter_dir = ws / '.round-runtime' / 'interaction'
            inter_dir.mkdir(parents=True, exist_ok=True)
            (inter_dir / '000000000001.json').write_text(json.dumps({
                'id': 'seg-rebuild-1', 'sequence': 1, 'input': '开场', 'messages': [{'kind': 'narration', 'speaker': '', 'text': '重建成功。'}],
            }, ensure_ascii=False), encoding='utf-8')
            (ws / save_store.RECENT_PLAYBACK_PATH).write_text('{corrupted json!!!', encoding='utf-8')
            _, _, rec_rebuilt = save_store.load_bundle(ws)
            self.assertEqual(len(rec_rebuilt['segments']), 1)
            self.assertEqual(rec_rebuilt['segments'][0]['id'], 'seg-rebuild-1')
        finally:
            td.cleanup()


if __name__ == '__main__':
    unittest.main()
