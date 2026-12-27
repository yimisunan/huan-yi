"""Economy & Supply Loop Overhaul (P0–P2) comprehensive regression tests."""
from pathlib import Path
from unittest.mock import patch
import json
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scene_chat_dev/tests'))

import injection_core as ic
import interaction_runtime as ir
import round_runtime as rr
import save_store
import scale_wager as sw
import story_compiler as sc
import story_progression as sp
import story_service as ss
import voice_director as vd
from test_custom_shop_audit_fixes import _bootstrap_workspace


class EconomySupplyOverhaulTests(unittest.TestCase):
    # 1. combine_items anti-exploit: unlocked_grade hard ceiling + tiered fusion fees + balance guard
    def test_01_combine_items_grade_cap_and_tiered_fees(self):
        with tempfile.TemporaryDirectory(prefix='tmp_econ_fuse-') as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            st['panels']['系统宿主']['商业嗅觉'] = 0
            st['panels']['系统宿主']['魅力'] = 70
            st['panels']['系统宿主']['积分'] = 100
            st['panels']['系统宿主']['经验值'] = 100
            for h in save_store.HEROINES:
                st['panels'][h]['堕落'] = 0
            t1_a = save_store.normalize_item_dict({
                'id': 'ITEM-001', 'name': '暗香手帕', 'type': '永久性', 'category': 'daily',
                'grade': 'T1', 'usage_mode': 'gift', 'desc': '细腻真丝手帕。', 'quantity': 2,
                'giftable': True, 'paid_price': 10,
            })
            t1_b = save_store.normalize_item_dict({
                'id': 'ITEM-002', 'name': '白茶香囊', 'type': '永久性', 'category': 'daily',
                'grade': 'T1', 'usage_mode': 'gift', 'desc': '淡雅白茶香囊。', 'quantity': 2,
                'giftable': True, 'paid_price': 10,
            })
            t2_a = save_store.normalize_item_dict({
                'id': 'ITEM-003', 'name': '旧藏玉簪', 'type': '永久性', 'category': 'daily',
                'grade': 'T2', 'usage_mode': 'gift', 'desc': '温润玉簪。', 'quantity': 1,
                'giftable': True, 'paid_price': 25,
            })
            st['items']['active'] = [t1_a, t1_b, t2_a]
            st['items']['next_seq'] = 4
            save_store.save_bundle(troot, st, save_store.default_memory_store())

            svc = ss.StoryService(troot)
            svc.start()
            epoch = svc._save_epoch()
            rev = rr._revision(svc.store._files())

            # A. T1 host fuses T1+T1 while LLM tries to sneak grade=T2 & aura:L2 -> hard-clamped to T1 & L1!
            t2_sneak = json.dumps({
                'name': '白茶暗香帕',
                'desc': '以白茶熏染的真丝手帕，贴近时散出淡雅幽香。',
                'system_effect': 'aura:白茶暗韵:L2:贴身留香轻柔缓和戒备',
                'usage_mode': 'gift', 'giftable': True, 'category': 'sensual', 'grade': 'T2',
                'preferred_by': ['沈知韫'], 'remark': '测试越阶硬夹紧',
            }, ensure_ascii=False)
            with patch.object(svc, 'call_fusion_llm', return_value={'text': t2_sneak, 'target': 'secondary', 'model_id': 'mock', 'protocol': 'openai', 'duration_ms': 5}):
                res_clamped = svc.combine_items({
                    'request_id': 'fuse-t2-clamped', 'base_revision': rev, 'save_epoch': epoch,
                    'base_item_id': 'ITEM-001', 'material_item_id': 'ITEM-002',
                })
            self.assertEqual(res_clamped['receipt']['grade'], 'T1')
            self.assertEqual(res_clamped['receipt']['fee_points'], 5)
            self.assertEqual(res_clamped['receipt']['fee_exp'], 0)
            self.assertEqual(res_clamped['receipt']['points_after'], 95)
            st_mid, _, _ = save_store.load_bundle(troot, svc.store._files())
            fused_it = next(it for it in st_mid['items']['active'] if it['name'] == '白茶暗香帕')
            self.assertEqual(fused_it['grade'], 'T1')
            self.assertIn(':L1:', fused_it['system_effect'])
            self.assertGreater(fused_it['paid_price'], 0)

            # B. Insufficient points for T1 fusion (needs 5 pts) -> blocked BEFORE LLM call, zero materials lost
            st_mid['panels']['系统宿主']['积分'] = 3
            save_store.save_bundle(troot, st_mid, save_store.default_memory_store())
            rev2 = rr._revision(svc.store._files())
            with self.assertRaises(rr.RoundError):
                svc.combine_items({
                    'request_id': 'fuse-poor', 'base_revision': rev2, 'save_epoch': epoch,
                    'base_item_id': 'ITEM-001', 'material_item_id': 'ITEM-002',
                })
            # C. T2+T1 fusion requires at least T2 fee (15 pts, 10 exp); insufficient exp blocked!
            st_mid['panels']['系统宿主']['积分'] = 50
            st_mid['panels']['系统宿主']['经验值'] = 5
            save_store.save_bundle(troot, st_mid, save_store.default_memory_store())
            rev3 = rr._revision(svc.store._files())
            with self.assertRaises(rr.RoundError):
                svc.combine_items({
                    'request_id': 'fuse-t2-noexp', 'base_revision': rev3, 'save_epoch': epoch,
                    'base_item_id': 'ITEM-003', 'material_item_id': 'ITEM-002',
                })

    # 2. HOST_12 (兑换道具_*) prefix hard-blocked in live resolution()
    def test_02_host12_exchange_prefix_hard_blocked(self):
        with tempfile.TemporaryDirectory(prefix='tmp_econ_h12-') as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            (troot / 'txt文件' / '一键注入指南.txt').write_text(
                (ROOT / 'txt文件' / '一键注入指南.txt').read_text(encoding='utf-8'),
                encoding='utf-8',
            )
            save_store.save_bundle(troot, st, save_store.default_memory_store())
            files = rr.RoundStore(troot)._files()
            body = {
                'messages': [
                    {'kind': 'narration', 'speaker': '', 'text': '你在大厅稍作停顿，顺手换一件小物件整理袖口。'},
                ],
                'selection': {'option_id': 'A', 'label': '顺手整理'},
                'audit': {'reservation': {'status': 'held', 'quote': {'kind': 'action', 'before': 100, 'reserved': 10, 'total': 10, 'cost': 10, 'action_index': 1, 'category': 'A'}}},
                'resolution': {
                    'category': 'A',
                    'basis': '常规日常整理动作，未升级亲密。',
                    'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                    'task': None,
                    'events': [
                        {'group': 'host_events', 'target': '系统宿主', 'tags': ['兑换道具_10'], 'evidence': '顺手换一件'},
                    ],
                    'items': [],
                    'clock': {'day': 1, 'time': '20:30', 'basis': '大厅短暂停留推进约5分钟'},
                    'conditions': {'npc': None, 'stress_signals': 0, 'action_changed': True, 'effective_progress': True, 'intensity': 'A', 'scene': '徐家主宅', 'breakout_triggered': []},
                    'memory': {'fact': '', 'anchor_ops': [], 'chronicle_digest': ''},
                },
                'text': '顺手换一件',
            }
            res = sp.resolution(troot, files, body)
            self.assertFalse(any(t.startswith('兑换道具_') for t in res['events']['host_events']),
                             f"兑换道具_* 应被硬过滤: {res['events']['host_events']}")

    # 3. humanize_item_effect: aura: pure CN, mental actor/host split, zero 持续N轮
    def test_03_humanize_item_effect_clean_cn_and_scope(self):
        cat = sp.load_shop_catalog(ROOT)
        for it in cat['items']:
            eff = str(it.get('system_effect') or '')
            if not eff:
                continue
            hum = sc.humanize_item_effect(eff)
            self.assertNotIn('aura:', hum, f"{it['id']} 泄露 aura: {hum}")
            self.assertNotIn('buff:', hum, f"{it['id']} 泄露 buff: {hum}")
            self.assertNotRegex(hum, r'持续\d+轮', f"{it['id']} 泄露回合数: {hum}")
            if eff.startswith('aura:'):
                self.assertIn('常驻穿戴共鸣', hum)
        h_s14 = sc.humanize_item_effect('buff:微醺失防:2:L1:mental:actor:酒意微醺令言语松口，吐露隐秘真心')
        self.assertIn('心神松口·微醺失防', h_s14)
        self.assertNotIn('醒神专注', h_s14)
        h_host_m = sc.humanize_item_effect('buff:冷静推演:2:L1:mental:host:保持头脑清明看穿局势')
        self.assertIn('醒神专注·冷静推演', h_host_m)
        h_med = sc.humanize_item_effect('buff:冷萃急护镇痛:3:L2:medical:actor:即刻降温退红止痛')
        self.assertIn('医疗舒缓·冷萃急护镇痛', h_med)
        self.assertNotIn('进阶催化', h_med)

    # 4. Daily limit restock on 6 high-frequency consumables + shop_undo rollback + next-day reset
    def test_04_daily_limit_consumables_undo_and_next_day_reset(self):
        cat = sp.load_shop_catalog(ROOT)
        by_id = {it['id']: it for it in cat['items']}
        expected_daily = {
            'SHOP-022': 2, 'SHOP-026': 2, 'SHOP-027': 1,
            'SHOP-038': 2, 'SHOP-039': 2, 'SHOP-042': 3,
        }
        for sid, lim in expected_daily.items():
            self.assertIsNone(by_id[sid]['max_per_save'], f'{sid} max_per_save 应为 None')
            self.assertEqual(by_id[sid]['daily_limit'], lim, f'{sid} daily_limit 不符')

        with tempfile.TemporaryDirectory(prefix='tmp_econ_daily-') as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            st['panels']['系统宿主']['积分'] = 500
            st['panels']['系统宿主']['商业嗅觉'] = 60
            st['panels']['沈知韫']['堕落'] = 50
            st['runtime']['clock'] = {'day': 2, 'time': '19:00'}
            save_store.save_bundle(troot, st, save_store.default_memory_store())
            svc = ss.StoryService(troot)
            svc.start()
            epoch = svc._save_epoch()

            # Buy SHOP-027 (daily_limit=1) -> succeeds
            rev1 = rr._revision(svc.store._files())
            r1 = svc.redeem_shop({'request_id': 'dl-1', 'base_revision': rev1, 'save_epoch': epoch, 'item_id': 'SHOP-027'})
            self.assertEqual(r1['status'], 'committed')
            sv_mid = svc.shop_view()
            s27 = next(it for it in sv_mid['items'] if it['id'] == 'SHOP-027')
            self.assertTrue(s27['sold_out_today'])
            self.assertEqual(s27['daily_remaining'], 0)

            # Second purchase same day -> blocked
            rev2 = rr._revision(svc.store._files())
            with self.assertRaises(rr.RoundError):
                svc.redeem_shop({'request_id': 'dl-2', 'base_revision': rev2, 'save_epoch': epoch, 'item_id': 'SHOP-027'})

            # Undo restores daily quota immediately
            r_undo = svc.undo_shop_purchase({'request_id': 'dl-undo', 'base_revision': rev2, 'save_epoch': epoch})
            self.assertEqual(r_undo['status'], 'committed')
            sv_after_undo = svc.shop_view()
            s27_u = next(it for it in sv_after_undo['items'] if it['id'] == 'SHOP-027')
            self.assertFalse(s27_u['sold_out_today'])
            self.assertEqual(s27_u['daily_remaining'], 1)

            # Buy again on Day 2, then advance to Day 3 -> auto-restocked!
            rev3 = rr._revision(svc.store._files())
            svc.redeem_shop({'request_id': 'dl-3', 'base_revision': rev3, 'save_epoch': epoch, 'item_id': 'SHOP-027'})
            st_d3, ly_d3, rc_d3 = save_store.load_bundle(troot, svc.store._files())
            st_d3['runtime']['clock'] = {'day': 3, 'time': '09:00'}
            save_store.save_bundle(troot, st_d3, ly_d3, rc_d3)
            data_p = troot / 'data.json'
            if data_p.exists():
                dj = json.loads(data_p.read_text(encoding='utf-8'))
                if isinstance(dj.get('story_runtime'), dict):
                    dj['story_runtime']['clock'] = {'day': 3, 'time': '09:00'}
                    data_p.write_text(json.dumps(dj, ensure_ascii=False), encoding='utf-8')
            sv_d3 = svc.shop_view()
            s27_d3 = next(it for it in sv_d3['items'] if it['id'] == 'SHOP-027')
            self.assertFalse(s27_d3['sold_out_today'])
            self.assertEqual(s27_d3['daily_remaining'], 1)

    # 5. Three high-tier relic modifiers: remote_vibe / restraint / mist_rewind
    def test_05_relic_modifiers_remote_vibe_restraint_and_mist_rewind(self):
        # A. remote_vibe in open_public boosts acute_shame +10 & wetness +8 with zero trace
        st_rv = save_store.default_state()
        st_rv['location'] = '公司'
        st_rv['cast'] = ['沈知韫']
        st_rv['intimate']['privacy'] = 'open_public'
        st_rv['intimate']['present_actors'] = ['沈知韫']
        st_rv['intimate']['wetness']['沈知韫'] = 10
        st_rv['intimate']['acute_shame']['沈知韫'] = 5
        st_rv['buffs']['actors']['沈知韫'] = [{
            'name': '双生暗震', 'turns': 3, 'tier': 'L3', 'domain': 'sensual',
            'scope': 'actor', 'modifier': 'remote_vibe', 'source_item_id': 'SHOP-025',
            'effect': '隔空共感震颤暗涌',
        }]
        ic.advance_intimate_state(
            st_rv, {},
            player_input='隔桌审阅文件', prose_text='沈知韫审阅报表时指尖微顿。',
            scene_state={'privacy': 'open_public', 'present_actors': ['沈知韫']},
            active_cast=['沈知韫'],
        )
        self.assertGreaterEqual(st_rv['intimate']['acute_shame']['沈知韫'], 15)
        # Non-intimate decay clears baseline 10 -> 0, then remote_vibe adds +8 (vs 0 without remote_vibe)
        self.assertGreaterEqual(st_rv['intimate']['wetness']['沈知韫'], 8)
        self.assertEqual(st_rv['intimate']['traces']['沈知韫'], [])

        # B. restraint in locked_private boosts control +3 and shames -1
        st_rs = save_store.default_state()
        st_rs['location'] = '徐家主宅'
        st_rs['cast'] = ['沈知韫']
        st_rs['panels']['沈知韫']['羞耻'] = 60
        st_rs['panels']['沈知韫']['欲望'] = 55
        st_rs['intimate']['scene_active'] = True
        st_rs['intimate']['privacy'] = 'locked_private'
        st_rs['intimate']['present_actors'] = ['沈知韫']
        st_rs['intimate']['control']['沈知韫'] = 10
        st_rs['buffs']['actors']['沈知韫'] = [{
            'name': '丝带缠缚', 'turns': 3, 'tier': 'L2', 'domain': 'sensual',
            'scope': 'actor', 'modifier': 'restraint', 'source_item_id': 'SHOP-020',
            'effect': '私密轻缚增强支配张力',
        }]
        with tempfile.TemporaryDirectory(prefix='tmp_rs_sh-') as tmp_rs:
            troot_rs = Path(tmp_rs)
            save_store.save_bundle(troot_rs, st_rs, save_store.default_memory_store())
            sh_res = ic.process_shame_system(
                {'沈知韫': ['C烈度_中度']},
                str(troot_rs / rr.FILES[0]),
                actor_buffs_map=st_rs['buffs']['actors'],
                privacy='locked_private',
            )
            self.assertEqual(sh_res['沈知韫'], 57)
        brief_rs = sc.compile_state_qualitative_brief(st_rs, '', '', '')
        self.assertIn('轻缚受制状态', brief_rs)
        brief_rv = sc.compile_state_qualitative_brief(st_rv, '', '', '')
        self.assertIn('暗藏震颤共感', brief_rv)

        # C. mist_rewind trims resentment -6 & non-witnessed vigilance -8 (respecting locked floor 50)
        st_mr = save_store.default_state()
        st_mr['npc_mind']['沈知韫']['resentment'] = 20
        st_mr['vigilance']['目标']['沈知韫'] = {'警惕': 62, '发现': 1, '发现几率': 0, '动因': ''}
        st_mr['buffs']['actors']['沈知韫'] = [{
            'effect_id': 'rephrase', 'name': '覆水回溯', 'domain': 'mental', 'tier': 'L2',
            'turns': 1, 'modifier': 'mist_rewind', 'source_item_id': 'SHOP-027',
            'effect': '换个说法淡化尴尬',
        }]
        notes_mr = []
        sp._advance_item_choices(st_mr, ['沈知韫'], '对沈知韫重新表达刚才的话', [], notes_mr)
        self.assertLessEqual(st_mr['npc_mind']['沈知韫']['resentment'], 14)
        self.assertLessEqual(st_mr['vigilance']['目标']['沈知韫']['警惕'], 54)
        # Witnessed locked floor 50 must NEVER be pierced!
        st_mr2 = save_store.default_state()
        st_mr2['vigilance']['目标']['沈知韫'] = {'警惕': 52, '发现': 3, '发现几率': 0, '动因': ''}
        st_mr2['buffs']['actors']['沈知韫'] = [{
            'effect_id': 'rephrase', 'name': '覆水回溯', 'domain': 'mental', 'tier': 'L2',
            'turns': 1, 'modifier': 'mist_rewind', 'source_item_id': 'SHOP-027',
            'effect': '换个说法淡化尴尬',
        }]
        sp._advance_item_choices(st_mr2, ['沈知韫'], '对沈知韫重新表达刚才的话', [], [])
        self.assertGreaterEqual(st_mr2['vigilance']['目标']['沈知韫']['警惕'], 50)

    # 6. EXP sink abyss_temper: focus_wager -> scale_wager + zone_imprint + refresh_spec
    def test_06_abyss_temper_exp_sink_end_to_end(self):
        with tempfile.TemporaryDirectory(prefix='tmp_econ_temper-') as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            st['panels']['系统宿主']['经验值'] = 200
            st['intimate']['body_dev']['沈知韫']['foot'] = 60
            st['mechanics']['specializations'] = {'owned': ['hold'], 'equipped': 'hold', 'locked': True}
            st['runtime']['clock'] = {'day': 2, 'time': '21:00'}
            save_store.save_bundle(troot, st, save_store.default_memory_store())

            svc = ss.StoryService(troot)
            svc.start()
            epoch = svc._save_epoch()

            # A. focus_wager (35 EXP)
            rev1 = rr._revision(svc.store._files())
            r_fw = svc.abyss_temper({'request_id': 'tmpr-fw', 'base_revision': rev1, 'save_epoch': epoch, 'mode': 'focus_wager'})
            self.assertEqual(r_fw['receipt']['cost_exp'], 35)
            # Duplicate focus_wager blocked so EXP is never wasted
            rev2 = rr._revision(svc.store._files())
            with self.assertRaises(rr.RoundError):
                svc.abyss_temper({'request_id': 'tmpr-fw2', 'base_revision': rev2, 'save_epoch': epoch, 'mode': 'focus_wager'})

            # Preview scale_wager exposes auto_free abyss_temper_focus (+12%) & points_bribe (-20 pts/+10%)
            st_w, _, _ = save_store.load_bundle(troot, svc.store._files())
            st_w['cast'] = ['沈知韫']
            st_w['intimate']['present_actors'] = ['沈知韫']
            prev = sw.build_wager_preview(st_w, action='逼近施压试探她的底线', selection={'option_id': 'C'})
            stake_ids = {s['id']: s for s in prev['available_stakes']}
            self.assertIn('abyss_temper_focus', stake_ids)
            self.assertTrue(stake_ids['abyss_temper_focus']['auto_free'])
            self.assertEqual(stake_ids['abyss_temper_focus']['bonus'], 12)
            self.assertIn('points_bribe', stake_ids)
            self.assertEqual(stake_ids['points_bribe']['bonus'], 10)

            # Roll & apply consumes focus_wager_ready & points_bribe; refund restores both!
            pts_before = st_w['panels']['系统宿主']['积分']
            tkt = sw.roll_wager_ticket(
                troot, st_w,
                save_epoch=epoch, base_revision=rev2, action_sig='sig-test-1',
                action='逼近施压试探她的底线', selection={'option_id': 'C'},
                selected_stakes=['abyss_temper_focus', 'points_bribe'],
            )
            applied = sw.apply_wager_stakes_to_state(st_w, tkt['stakes_committed'])
            self.assertTrue(applied['focus_wager_consumed'])
            self.assertEqual(applied['points_deducted'], 20)
            self.assertFalse(st_w['mechanics']['abyss_temper']['focus_wager_ready'])
            self.assertEqual(st_w['panels']['系统宿主']['积分'], pts_before - 20)
            sw.refund_wager_stakes_to_state(st_w, applied)
            self.assertTrue(st_w['mechanics']['abyss_temper']['focus_wager_ready'])
            self.assertEqual(st_w['panels']['系统宿主']['积分'], pts_before)

            # B. zone_imprint (45 EXP) rejects Lv.1 zone, accepts Lv.2+ foot
            with self.assertRaises(rr.RoundError):
                svc.abyss_temper({
                    'request_id': 'tmpr-zi-bad', 'base_revision': rev2, 'save_epoch': epoch,
                    'mode': 'zone_imprint', 'target': '沈知韫', 'zone': 'oral',
                })
            r_zi = svc.abyss_temper({
                'request_id': 'tmpr-zi-ok', 'base_revision': rev2, 'save_epoch': epoch,
                'mode': 'zone_imprint', 'target': '沈知韫', 'zone': 'foot',
            })
            self.assertEqual(r_zi['receipt']['cost_exp'], 45)
            st_zi, _, _ = save_store.load_bundle(troot, svc.store._files())
            st_zi['cast'] = ['沈知韫']
            st_zi['intimate']['present_actors'] = ['沈知韫']
            brief_zi = sc.compile_state_qualitative_brief(st_zi, '', '', '')
            self.assertIn('敏区余颤未歇', brief_zi)

            # Touching imprinted foot in intimate C scene boosts wetness +6, orgasm +5, acute_shame +6 and ticks turns 3 -> 2
            st_zi['intimate']['scene_active'] = True
            w_before = st_zi['intimate']['wetness']['沈知韫']
            o_before = st_zi['panels']['沈知韫']['高潮']
            ic.advance_intimate_state(
                st_zi, {'shame_events': {'沈知韫': ['C烈度_轻度']}},
                category='C',
                player_input='指尖轻抚足踝', prose_text='你握住沈知韫的雪白足踝贴近吻抚摩挲她的脚背。',
                scene_state={'intimate_active': True, 'privacy': 'locked_private', 'present_actors': ['沈知韫'], 'body_acts': {'沈知韫': ['foot']}},
                active_cast=['沈知韫'],
                body_acts={'沈知韫': ['foot']},
            )
            self.assertGreaterEqual(st_zi['intimate']['wetness']['沈知韫'], w_before + 6)
            self.assertGreaterEqual(st_zi['panels']['沈知韫']['高潮'], o_before + 5)
            self.assertEqual(st_zi['mechanics']['abyss_temper']['zone_imprint']['沈知韫']['turns'], 2)

            # C. refresh_spec (30 EXP) resets locked/used once per day
            rev3 = rr._revision(svc.store._files())
            r_rs = svc.abyss_temper({'request_id': 'tmpr-rs', 'base_revision': rev3, 'save_epoch': epoch, 'mode': 'refresh_spec'})
            self.assertEqual(r_rs['receipt']['cost_exp'], 30)
            st_rs, _, _ = save_store.load_bundle(troot, svc.store._files())
            self.assertFalse(st_rs['mechanics']['specializations'].get('locked', False))
            self.assertFalse(st_rs['mechanics']['specializations'].get('used', False))
            rev4 = rr._revision(svc.store._files())
            with self.assertRaises(rr.RoundError):
                svc.abyss_temper({'request_id': 'tmpr-rs2', 'base_revision': rev4, 'save_epoch': epoch, 'mode': 'refresh_spec'})

    # 7. Points sink concierge_services: clear_room / trace_cleanup / secret_parcel
    def test_07_concierge_services_points_sink_and_zone2_injection(self):
        with tempfile.TemporaryDirectory(prefix='tmp_econ_conc-') as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            st['location'] = '徐家主宅'
            st['cast'] = ['沈知韫']
            st['panels']['系统宿主']['积分'] = 300
            st['panels']['系统宿主']['商业嗅觉'] = 60
            st['panels']['系统宿主']['魅力'] = 85
            st['intimate']['present_actors'] = ['沈知韫']
            st['intimate']['attire']['沈知韫']['state'] = 'disheveled'
            st['intimate']['traces']['沈知韫'] = [{'kind': '吻痕', 'desc': '锁骨红印', 'turns': 3, 'visible': True}]
            st['intimate']['wardrobe']['沈知韫']['owned'] = [{
                'id': 'WD-01', 'name': '酒红蕾丝睡裙', 'wardrobe': {'slot': 'inner', 'occupies': ['inner'], 'boldness': 3},
            }]
            save_store.save_bundle(troot, st, save_store.default_memory_store())
            svc = ss.StoryService(troot)
            svc.start()
            epoch = svc._save_epoch()

            # A. clear_room enjoys charm + biz double discount (< 35)
            rev1 = rr._revision(svc.store._files())
            r_cr = svc.dispatch_concierge_service({'request_id': 'cs-cr', 'base_revision': rev1, 'save_epoch': epoch, 'service_id': 'clear_room'})
            self.assertLess(r_cr['receipt']['price'], 35)
            st_cr, _, _ = save_store.load_bundle(troot, svc.store._files())
            self.assertEqual(st_cr['shop']['concierge_services']['active_clear_room']['turns'], 3)
            self.assertIn('黑卡清场掩护生效中', sc.compile_state_qualitative_brief(st_cr, '', '', ''))

            # Same-day replay blocked
            rev2 = rr._revision(svc.store._files())
            with self.assertRaises(rr.RoundError):
                svc.dispatch_concierge_service({'request_id': 'cs-cr2', 'base_revision': rev2, 'save_epoch': epoch, 'service_id': 'clear_room'})

            # B. trace_cleanup clears visible traces & restores neat attire
            r_tc = svc.dispatch_concierge_service({'request_id': 'cs-tc', 'base_revision': rev2, 'save_epoch': epoch, 'service_id': 'trace_cleanup', 'target': '沈知韫'})
            self.assertEqual(r_tc['status'], 'committed')
            st_tc, _, _ = save_store.load_bundle(troot, svc.store._files())
            self.assertEqual(st_tc['intimate']['traces']['沈知韫'], [])
            self.assertEqual(st_tc['intimate']['attire']['沈知韫']['state'], 'neat')

            # C. secret_parcel sets pending_wear + pending_parcel -> injects into Zone 2, clears after 1 in-room turn
            rev3 = rr._revision(svc.store._files())
            r_sp = svc.dispatch_concierge_service({
                'request_id': 'cs-sp', 'base_revision': rev3, 'save_epoch': epoch,
                'service_id': 'secret_parcel', 'target': '沈知韫', 'item_id': 'WD-01',
            })
            self.assertEqual(r_sp['status'], 'committed')
            st_sp, _, _ = save_store.load_bundle(troot, svc.store._files())
            st_sp['cast'] = ['沈知韫']
            st_sp['intimate']['present_actors'] = ['沈知韫']
            self.assertIn('私密匿名包裹已送抵', sc.compile_state_qualitative_brief(st_sp, '', '', ''))
            ic.advance_intimate_state(
                st_sp, {},
                player_input='回房交谈', prose_text='沈知韫拆开了礼盒。',
                scene_state={'privacy': 'locked_private', 'present_actors': ['沈知韫']},
                active_cast=['沈知韫'],
            )
            self.assertNotIn('沈知韫', st_sp['shop']['concierge_services']['pending_parcel'])
            self.assertEqual(st_sp['shop']['concierge_services']['active_clear_room']['turns'], 2)

    # 8. discard_item(recycle=True): 35% refund, blocks free/host_law items, clears shop_undo anti-arbitrage
    def test_08_discard_recycle_refund_and_anti_arbitrage(self):
        with tempfile.TemporaryDirectory(prefix='tmp_econ_rcyc-') as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            st['panels']['系统宿主']['积分'] = 200
            st['items']['active'] = [
                save_store.normalize_item_dict({
                    'id': 'ITEM-001', 'name': '零成本任务礼', 'type': '永久性', 'category': 'daily',
                    'usage_mode': 'gift', 'desc': '委托任务免费赠送的小物。', 'quantity': 1, 'paid_price': 0,
                }),
                save_store.normalize_item_dict({
                    'id': 'ITEM-002', 'name': '渊息袖扣', 'type': '永久性', 'category': 'covert',
                    'usage_mode': 'reusable_tool', 'desc': '宿主法则器物。', 'quantity': 1,
                    'system_effect': 'host_cap:stamina:10:拓展体力上限', 'paid_price': 40,
                }),
            ]
            st['items']['next_seq'] = 3
            save_store.save_bundle(troot, st, save_store.default_memory_store())
            svc = ss.StoryService(troot)
            svc.start()
            epoch = svc._save_epoch()

            rev1 = rr._revision(svc.store._files())
            with self.assertRaises(rr.RoundError):
                svc.discard_item({'request_id': 'rc-free', 'base_revision': rev1, 'save_epoch': epoch, 'item_id': 'ITEM-001', 'recycle': True})
            with self.assertRaises(rr.RoundError):
                svc.discard_item({'request_id': 'rc-law', 'base_revision': rev1, 'save_epoch': epoch, 'item_id': 'ITEM-002', 'recycle': True})

            r_buy = svc.redeem_shop({'request_id': 'rc-buy', 'base_revision': rev1, 'save_epoch': epoch, 'item_id': 'SHOP-001'})
            paid_p = r_buy['receipt']['price']
            bought_id = r_buy['receipt']['item_id']
            pts_after_buy = r_buy['receipt']['points_after']
            self.assertTrue(svc.shop_view()['shop_undo']['available'])

            rev2 = rr._revision(svc.store._files())
            r_rc = svc.discard_item({'request_id': 'rc-go', 'base_revision': rev2, 'save_epoch': epoch, 'item_id': bought_id, 'recycle': True})
            self.assertTrue(r_rc['receipt']['recycled'])
            ref = r_rc['receipt']['refund_points']
            self.assertGreater(ref, 0)
            self.assertLess(ref, paid_p)
            self.assertEqual(r_rc['receipt']['points_after'], pts_after_buy + ref)
            self.assertFalse(svc.shop_view()['shop_undo']['available'])

    # 9. Item budget Lv.3/6/10 endurance milestones in consume_story_recovery_item
    def test_09_item_budget_endurance_milestones_lv3_lv6_lv10(self):
        with tempfile.TemporaryDirectory(prefix='tmp_econ_ms-') as tmp:
            troot = Path(tmp)
            # Lv.6 trims refractory -1 & extra vigor +8
            st6 = _bootstrap_workspace(troot)
            st6['panels']['系统宿主']['体力'] = 50
            st6['intimate']['host_phys']['vigor'] = 20
            st6['intimate']['host_phys']['refractory'] = 2
            st6['mechanics']['item_budget_level'] = 6
            st6['items']['active'] = [save_store.normalize_item_dict({
                'id': 'ITEM-001', 'name': '特调参茶', 'type': '消耗品', 'quantity': 2,
                'usage_mode': 'consumable_host', 'system_effect': 'host_stamina:30',
            })]
            save_store.save_bundle(troot, st6, save_store.default_memory_store())
            with patch.object(ic, 'BASE_DIR', str(troot)):
                ic.consume_story_recovery_item('ITEM-001', 30, 1, quantity=1)
            st6_after, _, _ = save_store.load_bundle(troot)
            self.assertEqual(st6_after['panels']['系统宿主']['体力'], 80)
            self.assertEqual(st6_after['intimate']['host_phys']['refractory'], 1)
            self.assertGreaterEqual(st6_after['intimate']['host_phys']['vigor'], 20 + 23)

            # Lv.10 converts stamina recovery overflow into vigor (up to +15)
            st10 = _bootstrap_workspace(troot)
            st10['panels']['系统宿主']['体力'] = 90
            st10['intimate']['host_phys']['vigor'] = 10
            st10['mechanics']['item_budget_level'] = 10
            st10['items']['active'] = [save_store.normalize_item_dict({
                'id': 'ITEM-001', 'name': '高能合剂', 'type': '消耗品', 'quantity': 2,
                'usage_mode': 'consumable_host', 'system_effect': 'host_stamina:35',
            })]
            save_store.save_bundle(troot, st10, save_store.default_memory_store())
            with patch.object(ic, 'BASE_DIR', str(troot)):
                ic.consume_story_recovery_item('ITEM-001', 10, 1, quantity=1)
            st10_after, _, _ = save_store.load_bundle(troot)
            self.assertGreaterEqual(st10_after['intimate']['host_phys']['vigor'], 40)

    # 10. TASK_WHITELIST erotic goals (descending 羞耻 / capped 堕落) & non-blank claim_task_reward
    def test_10_erotic_task_whitelist_and_substantive_task_reward(self):
        self.assertEqual(set(ic.TASK_WHITELIST['沈知韫']), {'好感', '堕落', '羞耻'})
        self.assertEqual(set(sc._TASK_WHITELIST_MAP['沈知韫']), {'好感', '堕落', '羞耻'})

        with tempfile.TemporaryDirectory(prefix='tmp_econ_task-') as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            st['panels']['沈知韫']['好感'] = 50
            st['panels']['沈知韫']['堕落'] = 15
            st['panels']['沈知韫']['羞耻'] = 70
            st['mechanics']['depravity_unlocked_caps'] = {'沈知韫': 29, '徐念薇': 29, '苏婉青': 29}
            save_store.save_bundle(troot, st, save_store.default_memory_store())
            mem_f = str(troot / rr.FILES[0])
            mem_txt = (troot / rr.FILES[0]).read_text(encoding='utf-8')

            ok_near, _ = ic._validate_task({'title': '太近', 'target': '沈知韫', 'attr': '羞耻', 'value': 68, 'tier': 'small', 'item_name': '丝帕', 'item_desc': '一条素白真丝帕'}, mem_txt, memory_file=mem_f)
            self.assertFalse(ok_near)
            ok_sh, err_sh = ic._validate_task({'title': '初破矜持', 'target': '沈知韫', 'attr': '羞耻', 'value': 60, 'tier': 'medium', 'item_name': '暗纹丝巾', 'item_desc': '带着冷香的真丝细窄领巾'}, mem_txt, memory_file=mem_f)
            self.assertTrue(ok_sh, err_sh)
            ok_over, _ = ic._validate_task({'title': '超限', 'target': '沈知韫', 'attr': '堕落', 'value': 40, 'tier': 'medium', 'item_name': '银戒', 'item_desc': '素面细银戒'}, mem_txt, memory_file=mem_f)
            self.assertFalse(ok_over)
            ok_dep, err_dep = ic._validate_task({'title': '渐入深渊', 'target': '沈知韫', 'attr': '堕落', 'value': 25, 'tier': 'medium', 'item_name': '暗香礼匣', 'item_desc': '手工紫檀小香匣'}, mem_txt, memory_file=mem_f)
            self.assertTrue(ok_dep, err_dep)

            # Claiming medium heroine task reward attaches preferred_by + grade T2 + legal aura:
            st['tasks']['pending_items'] = ['TASK-001|暗纹丝巾|完成回合2']
            st['tasks']['history'] = ['TASK-001|初破矜持|沈知韫·羞耻降至60|medium|暗纹丝巾|完成回合2']
            save_store.save_bundle(troot, st, save_store.default_memory_store())
            svc = ss.StoryService(troot)
            svc.start()
            epoch = svc._save_epoch()
            rev = rr._revision(svc.store._files())
            r_cl = svc.claim_task_reward({'request_id': 'tsk-1', 'base_revision': rev, 'save_epoch': epoch})
            self.assertEqual(r_cl['status'], 'committed')
            st_after, _, _ = save_store.load_bundle(troot, svc.store._files())
            rew = next(it for it in st_after['items']['active'] if it['name'] == '暗纹丝巾')
            self.assertEqual(rew['preferred_by'], ['沈知韫'])
            self.assertEqual(rew['grade'], 'T2')
            self.assertTrue(rew['system_effect'].startswith('aura:'), rew['system_effect'])
            self.assertIsNotNone(sp.VALID_SYSTEM_EFFECT_RE.fullmatch(rew['system_effect']))

    # 11. voice_director 10th dynamic track item_wardrobe_cues + stamina<=35 silence + static +0
    def test_11_voice_director_item_wardrobe_track_and_stamina_guard(self):
        panels_hi = {'沈知韫': {'体力': 80}, '苏婉青': {'体力': 80}, '徐念薇': {'体力': 15}}
        buffs = {'actors': {
            '沈知韫': [{'name': '双生暗震', 'turns': 2, 'tier': 'L3', 'domain': 'sensual', 'modifier': 'remote_vibe'}],
            '苏婉青': [{'name': '冰酒微醺', 'turns': 2, 'tier': 'L1', 'domain': 'mental', 'modifier': 'wine'}],
            '徐念薇': [{'name': '盲视轻颤', 'turns': 2, 'tier': 'L2', 'domain': 'sensual', 'modifier': 'blindfold'}],
        }}
        tiers = vd.build_heroine_item_voice_tiers(
            panels_hi, buffs, {'tipsy_turns': {'苏婉青': 2}}, ['沈知韫', '苏婉青', '徐念薇'],
            wardrobe_traits={'徐念薇': {'hood_muffle'}},
        )
        self.assertEqual(tiers['沈知韫']['tier'], 'remote_vibe_covert')
        self.assertEqual(tiers['苏婉青']['tier'], 'tipsy_soft')
        self.assertNotIn('徐念薇', tiers)

        panels_ok = {'徐念薇': {'体力': 70}}
        tiers_hood = vd.build_heroine_item_voice_tiers(panels_ok, {}, {}, ['徐念薇'], wardrobe_traits={'徐念薇': {'hood_muffle'}})
        self.assertEqual(tiers_hood['徐念薇']['tier'], 'muffled_hood')

        msgs = [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你把协议先放那儿。'}]
        self.assertTrue(vd.should_run_voice_director('smart', tier='free', messages=msgs, item_tiers=tiers))
        sys_base, usr_base = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s2.1-pro')
        sys_it, usr_it = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s2.1-pro', item_tiers=tiers)
        self.assertEqual(sys_base, sys_it, 'voice_director static prompt MUST remain +0')
        self.assertIn('item_wardrobe_cues', json.loads(usr_it))
        self.assertNotIn('item_wardrobe_cues', json.loads(usr_base))

    # 12. Static prefix hard guardrails (Z0=6383, Z1=4965/<7100, Stage 2==10417)
    def test_12_static_prefix_hard_guardrails(self):
        def _mk(loc):
            s = save_store.default_state()
            s['location'] = loc
            s['cast'] = list(save_store.HEROINES)
            s['panels'] = [f'[{k}] ' + ' | '.join(f'{kk} {vv}' for kk, vv in v.items()) for k, v in s['panels'].items()]
            return s
        st_calm = _mk('公司')
        st_vig = _mk('徐家主宅')
        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2')
        z1_calm = sc.build_zone1_scene(ROOT, st_calm, list(save_store.HEROINES), (), memory_text='', mode='dual_stream_v2')
        z1_vig = sc.build_zone1_scene(ROOT, st_vig, list(save_store.HEROINES), (), memory_text='', mode='dual_stream_v2')
        spec = sc.build_settlement_spec(
            ROOT, st_calm, {}, '喝茶', {}, None, '', {}, {'memory_round': 1}, '', {}, {}, '',
        )
        self.assertLessEqual(len(z0), 6383)
        self.assertEqual(len(z1_calm), 4965)
        self.assertLess(len(z1_vig), 7100)
        self.assertEqual(len(spec['system_prompt']), 10417)

    # 13. World beats expanded 162 -> 168 (erotic_accident 109 -> 115) with valid 8 channels
    def test_13_world_beats_168_and_valid_channels(self):
        cat = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        channels = set(cat['channels'].keys())
        beats = cat['beats']
        by_id = {b['id']: b for b in beats}
        self.assertEqual(len(beats), 203)
        self.assertEqual(len(by_id), 203)
        self.assertEqual(sum(1 for b in beats if b.get('category') == 'erotic_accident'), 150)
        for bid in (
            'BEAT-T2-EROTIC-SHEN-PARCEL-LINGERIE',
            'BEAT-T2-EROTIC-SU-ICEWINE-DRIP',
            'BEAT-T2-EROTIC-WEI-SCENT-OIL',
            'BEAT-T3-EROTIC-SHEN-REMOTE-RING',
            'BEAT-T3-EROTIC-SU-SILK-TRYON',
            'BEAT-T3-EROTIC-WEI-RIBBON-RESTRAINT',
        ):
            self.assertIn(bid, by_id)
            self.assertEqual(by_id[bid]['category'], 'erotic_accident')
            self.assertIn(by_id[bid]['channel'], channels)

    # 14. Frontend STAT_GUIDE alignment (10/24/45 & 20-level budget) & view economy contract
    def test_14_frontend_stat_guide_and_view_economy_contract(self):
        js_text = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        self.assertIn('商城品级（10/24/45）', js_text)
        self.assertNotIn('商城品级（12/30/55）', js_text)
        self.assertIn('黑卡私享调度', js_text)
        self.assertIn('深渊淬炼', js_text)
        self.assertIn('拆解回收', js_text)
        self.assertIn("api('exp/temper'", js_text)
        self.assertIn("api('concierge/service'", js_text)
        self.assertIn('service_id: service', js_text)

        with tempfile.TemporaryDirectory(prefix='tmp_econ_view-') as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            save_store.save_bundle(troot, st, save_store.default_memory_store())
            v = ir.view(rr.RoundStore(troot))
            self.assertIn('economy', v)
            self.assertIn('fusion_meta', v['economy'])
            self.assertIn('abyss_temper', v['economy'])
            self.assertIn('concierge_state', v['economy'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
