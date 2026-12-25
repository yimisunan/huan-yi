"""Comprehensive verification suite for v4 adult mechanics (host desire/vigor/floor guard, 5-zone body dev & signature zones, 5-tier Charm rework, and Private Keepsakes vault)."""
import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scene_chat_dev/tests'))

from test_interaction import fixture
import injection_core as ic
import interaction_runtime as ir
import round_runtime as rr
import save_store
import story_compiler as sc
import story_progression as sp
import story_service as ss


def _bind_engine(root: Path):
    prev = (ic.BASE_DIR, ic.DATA_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE)
    ic.BASE_DIR = str(root)
    ic.DATA_DIR = str(root / '存档')
    ic.MEMORY_FILE = str(root / save_store.RENDERED_MEMORY_PATH)
    ic.ITEM_FILE = str(root / save_store.RENDERED_ITEMS_PATH)
    ic.DATA_JSON_FILE = str(root / 'data.json')
    return prev


def _restore_engine(prev):
    ic.BASE_DIR, ic.DATA_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE = prev


def _files_snapshot(root: Path):
    files = {p: (root / p).read_bytes() for p in rr.FILES if (root / p).is_file()}
    for extra in ('data.json', save_store.SAVE_STATE_PATH, save_store.MEMORY_LAYERS_PATH, save_store.RECENT_PLAYBACK_PATH):
        fp = root / extra
        if fp.is_file():
            files[extra] = fp.read_bytes()
    return files


class AdultSystemsV4Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = fixture(Path(self.tmp.name), progression=True)
        self.prev = _bind_engine(self.root)

    def tearDown(self):
        _restore_engine(self.prev)
        self.tmp.cleanup()

    def _load(self):
        return save_store.load_bundle(self.root)

    def _save(self, st, ly, rc=None):
        save_store.save_bundle(self.root, st, ly, rc)

    def test_01_host_desire_edging_release_synced_climax_and_track_a_sovereignty(self):
        st, ly, rc = self._load()
        st['panels']['系统宿主']['魅力'] = 70
        st['intimate']['scene_active'] = True
        st['intimate']['host_phys'] = {'desire': 80, 'climax': 75, 'vigor': 90, 'release_count': 0, 'edging_streak': 0, 'fetishes': []}

        # High desire push without release -> reaches 100 edging state; NEVER auto-releases (Track A sovereignty)
        meta1 = ic.advance_intimate_state(
            st,
            {'shame_events': {'沈知韫': ['C烈度_重度']}, 'ds_events': {'沈知韫': ['刺激_物理']}},
            scene_state={'body_acts': {'沈知韫': ['foot']}},
            active_cast=['沈知韫'],
            category='C',
            prose_text='沈知韫用黑丝玉足蹭着他的膝盖。',
        )
        hp = st['intimate']['host_phys']
        self.assertEqual(hp['desire'], 100)
        self.assertEqual(hp['release_count'], 0)
        self.assertEqual(hp['edging_streak'], 1)
        self.assertFalse(meta1['synced_climax'])
        self.assertLess(hp['vigor'], 90)

        # Edging bonus (+0.10) feeds heroine orgasm multiplier
        st['panels']['沈知韫']['欲望'] = 80
        st['panels']['沈知韫']['堕落'] = 40
        st['panels']['沈知韫']['高潮'] = 0
        self._save(st, ly, rc)
        org_no_edge = ic.process_desire_stamina_system({'沈知韫': ['高潮_中度累积']}, ic.MEMORY_FILE, host_desire=30)['沈知韫']['高潮']
        org_with_edge = ic.process_desire_stamina_system({'沈知韫': ['高潮_中度累积']}, ic.MEMORY_FILE, host_desire=90)['沈知韫']['高潮']
        self.assertGreater(org_with_edge, org_no_edge)

        # Explicit host release + heroine climax -> synced_climax + milestone +1 Charm + reset desire to 20
        charm_before = st['panels']['系统宿主']['魅力']
        meta2 = ic.advance_intimate_state(
            st,
            {'shame_events': {'沈知韫': ['内射_常规']}, 'ds_events': {'沈知韫': ['触发高潮_绝顶清算']}},
            scene_state={'host_release': True, 'intimate_active': True},
            active_cast=['沈知韫'],
            category='C',
            prose_text='徐志北内射沈知韫。',
        )
        self.assertTrue(meta2['synced_climax'])
        self.assertEqual(meta2['charm_milestone_gain'], 1)
        self.assertEqual(st['panels']['系统宿主']['魅力'], charm_before + 1)
        self.assertEqual(st['intimate']['host_phys']['release_count'], 1)
        self.assertEqual(st['intimate']['host_phys']['desire'], 20)
        self.assertEqual(st['intimate']['host_phys']['edging_streak'], 0)

        # Overnight sleep restores vigor=100; high residual desire stays 25, low clears to 0
        st['intimate']['host_phys']['desire'] = 80
        st['intimate']['host_phys']['vigor'] = 22
        ic.advance_intimate_state(st, {}, sleep_kind='overnight')
        self.assertEqual(st['intimate']['host_phys']['vigor'], 100)
        self.assertEqual(st['intimate']['host_phys']['desire'], 25)
        ic.advance_intimate_state(st, {}, sleep_kind='overnight')
        self.assertEqual(st['intimate']['host_phys']['desire'], 0)

    def test_02_intimate_stamina_1_2_3_floor_guard_vigor_pool_and_no_midsex_rest(self):
        st, ly, rc = self._load()
        st['panels']['系统宿主']['体力'] = 10
        st['intimate']['scene_active'] = True
        st['intimate']['session_beats'] = 1
        st['intimate']['host_phys'] = {'desire': 50, 'vigor': 75, 'release_count': 0, 'edging_streak': 0, 'fetishes': []}
        self._save(st, ly, rc)
        files = _files_snapshot(self.root)

        # Active costs are 1/2/3 and stamina guard is active with floor=10
        self.assertEqual(sp.active_costs(self.root, files), {'A': 1, 'B': 2, 'C': 3})
        guard = sp.stamina_guard_info(self.root, files)
        self.assertTrue(guard['active'])
        self.assertEqual(guard['floor'], 10)

        # At stamina=10 with vigor=75, CUSTOM & C quote charge 0 stamina (vigor absorbs effort)
        q_c = sp.quote(self.root, files, {'segment_id': 'seg-0001', 'option_id': 'C'}, '继续深入')
        q_custom = sp.quote(self.root, files, {'segment_id': 'seg-0001', 'option_id': 'CUSTOM'}, '换个姿势贴紧')
        self.assertEqual(q_c['total'], 0)
        self.assertEqual(q_custom['total'], 0)
        self.assertEqual(q_custom['after'], 10)
        self.assertTrue(q_custom['stamina_guard'])

        # At stamina=12 with guard active, C raw=3 is capped to 2 (floor=10)
        st['panels']['系统宿主']['体力'] = 12
        self._save(st, ly, rc)
        files12 = _files_snapshot(self.root)
        q12 = sp.quote(self.root, files12, {'segment_id': 'seg-0001', 'option_id': 'C'}, '继续')
        self.assertEqual(q12['total'], 2)
        self.assertEqual(q12['after'], 10)

        # When vigor drops below 15, floor guard turns off
        st['intimate']['host_phys']['vigor'] = 10
        self._save(st, ly, rc)
        files_low_v = _files_snapshot(self.root)
        self.assertFalse(sp.stamina_guard_info(self.root, files_low_v)['active'])
        q_unguarded = sp.quote(self.root, files_low_v, {'segment_id': 'seg-0001', 'option_id': 'C'}, '继续')
        self.assertEqual(q_unguarded['total'], 3)

        # Recovery item also restores vigor (+15 / +25)
        st['panels']['系统宿主']['体力'] = 60
        st['intimate']['host_phys']['vigor'] = 40
        st['items']['active'] = [{
            'id': 'ITEM-777', 'name': '参茶补气膏', 'type': '临时性', 'category': 'daily',
            'usage_mode': 'consumable_host', 'desc': '温补体力与精力', 'quantity': 1,
            'status': '仓库中', 'location': '无', 'target': '未使用', 'duration': '无',
            'expire_rule': '无', 'usage_record': '无', 'remark': '测试',
            'system_effect': 'host_stamina:15', 'giftable': False,
        }]
        self._save(st, ly, rc)
        ic.consume_story_recovery_item('ITEM-777', 15, 1)
        st_after, _, _ = self._load()
        self.assertEqual(st_after['panels']['系统宿主']['体力'], 75)
        self.assertEqual(st_after['intimate']['host_phys']['vigor'], 65)

    def test_03_heroine_5_zone_body_development_signature_zones_and_prose_fallback(self):
        st, ly, rc = self._load()
        st['panels']['沈知韫']['羞耻'] = 70
        st['panels']['沈知韫']['欲望'] = 50
        st['panels']['沈知韫']['高潮'] = 0
        self._save(st, ly, rc)

        # Signature zone (沈知韫 -> foot) gives extra -1 shame drop & +3 desire
        shame_plain = ic.process_shame_system({'沈知韫': ['C烈度_中度']}, ic.MEMORY_FILE, host_charm=70, body_acts={'沈知韫': ['hand']})['沈知韫']
        shame_sig = ic.process_shame_system({'沈知韫': ['C烈度_中度']}, ic.MEMORY_FILE, host_charm=70, body_acts={'沈知韫': ['foot']})['沈知韫']
        self.assertEqual(shame_plain - shame_sig, 1)

        ds_plain = ic.process_desire_stamina_system({'沈知韫': ['刺激_物理']}, ic.MEMORY_FILE, body_acts={'沈知韫': ['hand']})['沈知韫']['欲望']
        ds_sig = ic.process_desire_stamina_system({'沈知韫': ['刺激_物理']}, ic.MEMORY_FILE, body_acts={'沈知韫': ['foot']})['沈知韫']['欲望']
        self.assertEqual(ds_sig - ds_plain, 3)

        # Prose fallback infers foot & chest when explicit body_acts omitted
        inferred = ic.infer_body_acts_from_prose(
            '沈知韫用黑丝玉足蹭着他的膝盖。',
            {'shame_events': {'沈知韫': ['C烈度_深度']}},
        )
        self.assertEqual(inferred, {'沈知韫': ['foot']})

        # Signature zone develops at 1.35x speed (deep base 8 -> 11 vs non-signature 8)
        ic.advance_intimate_state(
            st,
            {'shame_events': {'沈知韫': ['C烈度_深度']}},
            scene_state={'body_acts': {'沈知韫': ['foot', 'hand']}},
            active_cast=['沈知韫'],
            category='C',
            prose_text='沈知韫用黑丝玉足轻轻蹭着他的掌心，脚踝微微绷直。',
        )
        self.assertEqual(st['intimate']['body_dev']['沈知韫']['foot'], 11)
        self.assertEqual(st['intimate']['body_dev']['沈知韫']['hand'], 8)

        # Crossing Lv.2 (>=50) triggers dev_milestones & +1 Charm
        st['intimate']['body_dev']['沈知韫']['foot'] = 44
        st['panels']['系统宿主']['魅力'] = 72
        meta_lv2 = ic.advance_intimate_state(
            st,
            {'shame_events': {'沈知韫': ['C烈度_深度']}},
            scene_state={'body_acts': {'沈知韫': ['foot']}},
            active_cast=['沈知韫'],
            category='C',
            prose_text='沈知韫用黑丝玉足蹭着他的膝盖。',
        )
        self.assertEqual(st['intimate']['body_dev']['沈知韫']['foot'], 55)
        self.assertEqual(len(meta_lv2['dev_milestones']), 1)
        self.assertEqual(meta_lv2['dev_milestones'][0]['level'], 2)
        self.assertEqual(st['panels']['系统宿主']['魅力'], 73)

        # Lv.3 body dev yields noticeably higher orgasm gain than Lv.0
        org_lv0 = ic.process_desire_stamina_system(
            {'沈知韫': ['高潮_中度累积']}, ic.MEMORY_FILE,
            body_dev={'沈知韫': {'foot': 0}}, body_acts={'沈知韫': ['foot']},
        )['沈知韫']['高潮']
        org_lv3 = ic.process_desire_stamina_system(
            {'沈知韫': ['高潮_中度累积']}, ic.MEMORY_FILE,
            body_dev={'沈知韫': {'foot': 90}}, body_acts={'沈知韫': ['foot']},
        )['沈知韫']['高潮']
        self.assertGreater(org_lv3, org_lv0)

    def test_04_five_tier_charm_affection_shame_orgasm_shop_discount_and_passive_growth(self):
        # Verify 5-tier ladder values
        self.assertEqual(ic.charm_tier_info(70)['shop_discount'], 1.0)
        self.assertEqual(ic.charm_tier_info(75)['shop_discount'], 0.90)
        self.assertEqual(ic.charm_tier_info(85)['shop_discount'], 0.85)
        self.assertEqual(ic.charm_tier_info(95)['shop_discount'], 0.85)
        self.assertEqual(ic.charm_tier_info(95)['name'], '深渊魅影')
        self.assertFalse(ic.charm_tier_info(95)['can_save'])
        self.assertTrue(ic.charm_tier_info(100)['can_save'])
        # Scheme B: charm tier keeps aff_bonus=0 while restoring shame_extra_drop (85+/95+: 1) and orgasm_mult_bonus (75+/85+/95+)
        self.assertEqual(ic.charm_tier_info(95)['aff_bonus'], 0)
        self.assertEqual(ic.charm_tier_info(75)['shame_extra_drop'], 0)
        self.assertEqual(ic.charm_tier_info(85)['shame_extra_drop'], 1)
        self.assertEqual(ic.charm_tier_info(95)['shame_extra_drop'], 1)
        self.assertAlmostEqual(ic.charm_tier_info(75)['orgasm_mult_bonus'], 0.03)
        self.assertAlmostEqual(ic.charm_tier_info(85)['orgasm_mult_bonus'], 0.06)
        self.assertAlmostEqual(ic.charm_tier_info(95)['orgasm_mult_bonus'], 0.09)

        st, ly, rc = self._load()
        st['panels']['沈知韫']['好感'] = 40
        st['panels']['沈知韫']['羞耻'] = 75
        st['panels']['沈知韫']['欲望'] = 50
        st['panels']['沈知韫']['高潮'] = 0
        self._save(st, ly, rc)

        # Affection gain stays uniform across Charm tiers (no flat aff_bonus)
        pos_aff_tag = ic._event_tag('AFFECTION_03')
        aff70 = ic.process_affection_system({'沈知韫': [pos_aff_tag]}, {}, ic.MEMORY_FILE, host_charm=70)['沈知韫']
        aff75 = ic.process_affection_system({'沈知韫': [pos_aff_tag]}, {}, ic.MEMORY_FILE, host_charm=75)['沈知韫']
        aff95 = ic.process_affection_system({'沈知韫': [pos_aff_tag]}, {}, ic.MEMORY_FILE, host_charm=95)['沈知韫']
        self.assertEqual(aff75, aff70)
        self.assertEqual(aff95, aff70)

        # Violation drop is not mitigated by Charm tier
        drop70 = ic.process_affection_system({}, {'沈知韫': ['C烈度_中度']}, ic.MEMORY_FILE, host_charm=70)['沈知韫']
        drop95 = ic.process_affection_system({}, {'沈知韫': ['C烈度_中度']}, ic.MEMORY_FILE, host_charm=95)['沈知韫']
        self.assertEqual(drop95, drop70)

        # Shame drop applies extra -1 at Charm >= 85 (Scheme B)
        sh70 = ic.process_shame_system({'沈知韫': ['C烈度_中度']}, ic.MEMORY_FILE, host_charm=70)['沈知韫']
        sh85 = ic.process_shame_system({'沈知韫': ['C烈度_中度']}, ic.MEMORY_FILE, host_charm=85)['沈知韫']
        sh95 = ic.process_shame_system({'沈知韫': ['C烈度_中度']}, ic.MEMORY_FILE, host_charm=95)['沈知韫']
        self.assertEqual(sh85, sh70 - 1)
        self.assertEqual(sh95, sh70 - 1)

        # Shop discount at Charm 85 (85%) in shop_view() AND redeem_shop_item()
        st['panels']['系统宿主']['积分'] = 200
        st['panels']['系统宿主']['经验值'] = 100
        st['panels']['系统宿主']['魅力'] = 85
        self._save(st, ly, rc)
        svc = ss.StoryService(self.root)
        sview = svc.shop_view()
        self.assertEqual(sview['charm_discount'], 0.85)
        first_item = next(it for it in sview['items'] if it.get('unlocked') and it['base_price'] >= 10)
        self.assertEqual(first_item['effective_price'], max(1, int(round(first_item['base_price'] * 0.85))))

        rev = rr._revision(_files_snapshot(self.root))
        res_buy = sp.redeem_shop_item(svc, {
            'request_id': 'buy-charm-disc-1',
            'base_revision': rev,
            'save_epoch': svc._save_epoch(),
            'item_id': first_item['id'],
        })
        self.assertEqual(res_buy['receipt']['price'], first_item['effective_price'])
        self.assertEqual(res_buy['receipt']['points_after'], 200 - first_item['effective_price'])

        # Passive skill upgrade consumes EXP and advances the target without injecting Charm
        rev2 = rr._revision(_files_snapshot(self.root))
        res_pas = sp.upgrade_passive_skill(svc, {
            'request_id': 'pas-charm-up-1',
            'base_revision': rev2,
            'save_epoch': svc._save_epoch(),
            'target': '沈知韫',
        })
        self.assertEqual(res_pas['receipt']['charm_gain'], 0)
        self.assertEqual(res_pas['receipt']['exp_after'], 80)
        st_post, _, _ = self._load()
        self.assertEqual(st_post['panels']['系统宿主']['魅力'], 85)

    def test_05_keepsakes_full_lifecycle_scene_state_actions_fetishes_and_view_compiler(self):
        st, ly, rc = self._load()
        st['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '主宅二楼走廊'}
        st['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '主卧整理衣物'}
        st['presence']['苏婉青'] = {'location': '市中心顶层公寓', 'reason': '公寓休息'}
        self._save(st, ly, rc)

        # 1. Validate scene_state.keepsake_adds via round_runtime._validate_scene_state
        ss_valid = rr._validate_scene_state({
            'keepsake_adds': [
                {'owner': '沈知韫', 'name': '酒红蕾丝贴身内裤', 'kind': 'panties', 'method': 'stolen', 'condition': 'fresh_warm', 'desc': '刚换下尚带温热淡香'},
                {'owner': '沈知韫', 'name': '超薄黑丝连裤袜', 'kind': 'stockings', 'method': 'stolen', 'condition': 'fresh_warm', 'desc': '脚尖处微带暖意'},
            ],
            'body_acts': {'沈知韫': ['foot']},
        }, ['沈知韫'])
        self.assertEqual(len(ss_valid['keepsake_adds']), 2)
        self.assertEqual(ss_valid['body_acts'], {'沈知韫': ['foot']})

        # 2. Register keepsakes deterministically via advance_intimate_state -> bypasses shop/task item anti-cheat
        meta = ic.advance_intimate_state(
            st,
            {'shame_events': {'沈知韫': ['C烈度_轻度']}},
            scene_state=ss_valid,
            active_cast=['沈知韫'],
            clock_str='第1天 22:10',
            location='徐家主宅',
        )
        self.assertEqual(len(meta['keepsakes_added']), 2)
        ks1_id = st['intimate']['keepsakes'][0]['id']
        ks2_id = st['intimate']['keepsakes'][1]['id']
        self.assertTrue(ks1_id.startswith('KS-'))
        # Stolen keepsake bumps host desire (+10 on top of C light +5)
        self.assertGreaterEqual(st['intimate']['host_phys']['desire'], 15)
        self.assertNotIn('fetishes', st['intimate']['host_phys'])
        self._save(st, ly, rc)

        # 3. Validate keepsake_action operations & preconditions
        files = _files_snapshot(self.root)
        op_sniff = ir.operation(self.root, files, {'code': 'keepsake_action', 'keepsake_id': ks1_id, 'action_type': 'sniff_play'}, explicit=True)
        self.assertEqual(op_sniff['action_type'], 'sniff_play')
        op_confront = ir.operation(self.root, files, {'code': 'keepsake_action', 'keepsake_id': ks1_id, 'action_type': 'confront'}, explicit=True)
        self.assertEqual(op_confront['action_type'], 'confront')

        # Confront fails when owner is NOT in current scene
        st['presence']['沈知韫']['location'] = '商业中心'
        self._save(st, ly, rc)
        with self.assertRaises(rr.RoundError):
            ir.operation(self.root, _files_snapshot(self.root), {'code': 'keepsake_action', 'keepsake_id': ks1_id, 'action_type': 'confront'}, explicit=True)
        st['presence']['沈知韫']['location'] = '徐家主宅'
        self._save(st, ly, rc)

        # 4. Execute sniff_play (+18 desire), confront (owner_aware=True), return_secret (removes item)
        des_before = st['intimate']['host_phys']['desire']
        ic.apply_interaction_operation({'code': 'keepsake_action', 'keepsake_id': ks1_id, 'action_type': 'sniff_play'})
        st_s, _, _ = self._load()
        self.assertEqual(st_s['intimate']['host_phys']['desire'], min(100, des_before + 18))

        ic.apply_interaction_operation({'code': 'keepsake_action', 'keepsake_id': ks1_id, 'action_type': 'confront'})
        st_c, _, _ = self._load()
        ks1_now = next(k for k in st_c['intimate']['keepsakes'] if k['id'] == ks1_id)
        self.assertTrue(ks1_now['owner_aware'])

        # 5. Check view() metadata & compiler qualitative brief include keepsakes, charm tier, body_zone_meta
        store = rr.RoundStore(self.root)
        v = ir.view(store, _files_snapshot(self.root))
        self.assertIn('host_charm_tier', v)
        self.assertIn('body_zone_meta', v)
        self.assertEqual(v['body_zone_meta']['level_labels'][0], '生涩防备')
        self.assertIn('keepsake_meta', v)
        self.assertTrue(len(v['intimate']['keepsakes']) == 2)

        mem_txt = (self.root / save_store.RENDERED_MEMORY_PATH).read_text(encoding='utf-8')
        brief = sc.compile_state_qualitative_brief(v, mem_txt)
        self.assertIn('宿主私密珍藏', brief)
        self.assertIn('失主已知', brief)
        self.assertIn('失主未觉', brief)

        # 6. return_secret removes ks2 from vault
        ic.apply_interaction_operation({'code': 'keepsake_action', 'keepsake_id': ks2_id, 'action_type': 'return_secret'})
        st_r, _, _ = self._load()
        self.assertEqual(len(st_r['intimate']['keepsakes']), 1)
        self.assertEqual(st_r['intimate']['keepsakes'][0]['id'], ks1_id)

    def test_06_persistence_txt_drift_kept_after_alias_charm_balance_and_daytime_cooling(self):
        st, ly, rc = self._load()
        st['panels']['系统宿主']['魅力'] = 76
        st['panels']['沈知韫']['羞耻'] = 88
        st['panels']['沈知韫']['堕落'] = 5
        st['intimate']['scene_active'] = True
        st['intimate']['host_phys']['desire'] = 95
        st['intimate']['body_dev']['沈知韫']['foot'] = 32
        self._save(st, ly, rc)

        # 1. kept_after alias normalizes cleanly to taken_intimate
        ss_alias = rr._validate_scene_state({
            'keepsake_adds': [
                {'owner': '沈知韫', 'name': '暗纹真丝睡袜', 'kind': 'stockings', 'method': 'kept_after', 'condition': 'fresh_warm'},
            ],
        }, ['沈知韫'])
        self.assertEqual(ss_alias['keepsake_adds'][0]['method'], 'taken_intimate')

        # 2. First synced_climax grants +1 Charm; second in SAME session is blocked by session_charm_gained anti-farming cap
        m1 = ic.advance_intimate_state(
            st,
            {'shame_events': {'沈知韫': ['外射_体表面部']}, 'ds_events': {'沈知韫': ['触发高潮_绝顶清算']}},
            scene_state={'intimate_active': True, **ss_alias},
            active_cast=['沈知韫'],
            category='C',
            prose_text='徐志北外射在沈知韫身上。',
        )
        self.assertTrue(m1['synced_climax'])
        self.assertEqual(m1['charm_milestone_gain'], 1)
        self.assertEqual(st['panels']['系统宿主']['魅力'], 77)
        self.assertTrue(st['intimate']['session_charm_gained'])

        st['intimate']['host_phys']['desire'] = 95
        m2 = ic.advance_intimate_state(
            st,
            {'shame_events': {'沈知韫': ['外射_体表面部']}, 'ds_events': {'沈知韫': ['触发高潮_绝顶清算']}},
            scene_state={'intimate_active': True},
            active_cast=['沈知韫'],
            category='C',
            prose_text='徐志北外射在沈知韫身上。',
        )
        self.assertTrue(m2['synced_climax'])
        self.assertEqual(m2['charm_milestone_gain'], 0)
        self.assertEqual(st['panels']['系统宿主']['魅力'], 77)

        # 3. Balanced Charm penalties: caught (-2), collapse (-1), premature keepsake confront (-1), floor 60
        m_caught = ic.advance_intimate_state(
            st,
            {'vigilance_events': {'沈知韫': ['目击确认']}},
            active_cast=['沈知韫'],
        )
        self.assertEqual(m_caught['charm_penalty'], 2)
        self.assertEqual(st['panels']['系统宿主']['魅力'], 75)

        ks_id = st['intimate']['keepsakes'][0]['id']
        m_premature = ic.advance_intimate_state(
            st,
            {},
            operation={'code': 'keepsake_action', 'keepsake_id': ks_id, 'action_type': 'confront'},
            active_cast=['沈知韫'],
        )
        self.assertEqual(m_premature['charm_penalty'], 1)
        self.assertEqual(st['panels']['系统宿主']['魅力'], 74)

        # Floor 60 guard prevents penalties from dragging Charm below 60
        st['panels']['系统宿主']['魅力'] = 61
        ic.advance_intimate_state(
            st,
            {'vigilance_events': {'沈知韫': ['证据实锤']}},
            sleep_kind='collapse',
            active_cast=['沈知韫'],
        )
        self.assertEqual(st['panels']['系统宿主']['魅力'], 60)

        # 4. Daytime non-intimate elapsed_hours >= 2 cools host desire naturally
        st['intimate']['scene_active'] = False
        st['intimate']['host_phys']['desire'] = 55
        ic.advance_intimate_state(st, {}, category='B', elapsed_hours=3)
        self.assertEqual(st['intimate']['host_phys']['desire'], 40)

        # 5. render_memory_txt renders host_phys, body_dev, and keepsakes; .txt drift preserves intimate JSON truth
        self._save(st, ly, rc)
        mem_path = self.root / save_store.RENDERED_MEMORY_PATH
        mem_txt = mem_path.read_text(encoding='utf-8')
        self.assertIn('宿主生理：欲望 40/100', mem_txt)
        self.assertIn('身体开发=玉足★32', mem_txt)
        self.assertIn('私密贴身珍藏：KS-001·沈知韫的暗纹真丝睡袜', mem_txt)

        # Simulate external .txt edit causing mem_drifted -> load_bundle must preserve intimate state intact
        mem_path.write_text(mem_txt + '\n', encoding='utf-8')
        st_reloaded, _, _ = self._load()
        self.assertEqual(st_reloaded['intimate']['body_dev']['沈知韫']['foot'], 32)
        self.assertEqual(len(st_reloaded['intimate']['keepsakes']), 1)
        self.assertEqual(st_reloaded['intimate']['keepsakes'][0]['method'], 'taken_intimate')

    def test_07_cleaner_save_slots_reset_and_github_sync_seed_protection(self):
        import importlib.util

        def _load_mod(path: Path, name: str):
            spec = importlib.util.spec_from_file_location(name, path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        cleaner = _load_mod(ROOT / '存档清理器.py', '_test_cleaner_v4')
        syncer = _load_mod(ROOT / '一键同步GitHub.py', '_test_sync_v4')

        # 1. GitHub sync protects 存档/save_state.json & data.json as seed-only once local saves exist
        self.assertTrue(syncer.is_seed_only(save_store.SAVE_STATE_PATH))
        self.assertTrue(syncer.is_seed_only(save_store.RENDERED_MEMORY_PATH))
        self.assertTrue(syncer.is_seed_only('data.json'))
        self.assertTrue(syncer._seed_dir_has_existing_data(self.root, '存档/'))

        # 2. Populate v4 progression, create save slot, reset to fresh save, then restore slot -> 100% intact
        st, ly, rc = self._load()
        st['panels']['系统宿主']['魅力'] = 88
        st['intimate']['host_phys']['desire'] = 64
        st['intimate']['host_phys']['vigor'] = 72
        st['intimate']['body_dev']['苏婉青']['chest'] = 58
        st['intimate']['keepsakes'] = [save_store.normalize_keepsake_dict({
            'id': 'KS-001', 'owner': '苏婉青', 'name': '浅粉蕾丝贴身内裤',
            'kind': 'panties', 'method': 'stolen', 'condition': 'fresh_warm',
        })]
        self._save(st, ly, rc)

        slot = cleaner.create_save_slot(self.root, label='v4打磨测试槽', kind='manual')
        self.assertEqual(slot['panel_summary']['host']['魅力'], 88)
        self.assertEqual(slot['panel_summary']['host']['私密珍藏'], 1)

        # Reset initializes fresh default v4 structure (no legacy corruption)
        cleaner._reset_files(self.root, keep_backup=False, no_prologue=True)
        st_fresh, _, _ = self._load()
        self.assertEqual(st_fresh['panels']['系统宿主']['魅力'], 70)
        self.assertEqual(st_fresh['intimate']['host_phys']['vigor'], 100)
        self.assertEqual(st_fresh['intimate']['keepsakes'], [])
        self.assertEqual(st_fresh['intimate']['body_dev']['苏婉青']['chest'], 0)

        # Restore slot recovers every single v4 field losslessly
        cleaner.restore_save_slot(self.root, slot['id'], auto_backup_current=False)
        st_back, _, _ = self._load()
        self.assertEqual(st_back['panels']['系统宿主']['魅力'], 88)
        self.assertEqual(st_back['intimate']['host_phys']['desire'], 64)
        self.assertEqual(st_back['intimate']['host_phys']['vigor'], 72)
        self.assertEqual(st_back['intimate']['body_dev']['苏婉青']['chest'], 58)
        self.assertEqual(len(st_back['intimate']['keepsakes']), 1)
        self.assertEqual(st_back['intimate']['keepsakes'][0]['name'], '浅粉蕾丝贴身内裤')


    def test_07_dual_physiology_climax_and_wetness_loop(self):
        st, ly, rc = self._load()
        # 1. Pure visual / keepsake play increases desire but MUST NOT raise climax
        st['intimate']['scene_active'] = False
        st['intimate']['host_phys']['desire'] = 60
        st['intimate']['host_phys']['climax'] = 0
        ic.advance_intimate_state(
            st,
            {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            active_cast=['沈知韫'],
            category='A',
            prose_text='独处时偷闻贴身衣物，呼吸灼热。',
            operation={'code': 'keepsake_action'},
        )
        self.assertEqual(st['intimate']['host_phys']['climax'], 0)

        # 2. Active intimate stimulation with fertile phase & high desire advances wetness -> attire=wet & boosts climax
        st['panels']['沈知韫']['欲望'] = 75
        st['panels']['沈知韫']['羞耻'] = 80
        st['intimate']['scene_active'] = True
        st['intimate']['wetness']['沈知韫'] = 45
        st['intimate']['host_phys']['desire'] = 80
        st['intimate']['host_phys']['climax'] = 85
        ic.advance_intimate_state(
            st,
            {'shame_events': {'沈知韫': ['C烈度_深度']}, 'ds_events': {}, 'host_events': []},
            active_cast=['沈知韫'],
            category='C',
            body_acts={'沈知韫': ['core']},
            physiology_map={'沈知韫': {'phase': '排卵危险期'}},
            prose_text='徐志北深深插入沈知韫体内，沈知韫的裙摆被浸湿了一大片。',
        )
        # Wetness crosses >=70 -> attire automatically becomes wet & trace added
        self.assertGreaterEqual(st['intimate']['wetness']['沈知韫'], 75)
        self.assertEqual(st['intimate']['attire']['沈知韫']['state'], 'wet')
        # Host climax climbs to 100 (full pending) WITHOUT auto-releasing (Volume 0 Rule A)
        self.assertEqual(st['intimate']['host_phys']['climax'], 100)
        self.assertEqual(st['intimate']['host_phys']['release_count'], 0)

        # 3. Compiler brief reflects both full climax (no auto-ejaculate) & high-shame wet contradiction
        self._save(st, ly, rc)
        mem_txt = (self.root / save_store.RENDERED_MEMORY_PATH).read_text(encoding='utf-8')
        store = rr.RoundStore(self.root)
        v = ir.view(store, _files_snapshot(self.root))
        brief = sc.compile_state_qualitative_brief(v, mem_txt)
        self.assertIn('射精临界已满', brief)
        self.assertIn('身体背叛的羞耻反差越刺眼', brief)

        # 4. Explicit host_release resets climax->0, increments release_count, sets refractory>=1
        ic.advance_intimate_state(
            st,
            {'shame_events': {'沈知韫': ['内射_常规']}, 'ds_events': {}, 'host_events': []},
            scene_state={'host_release': True},
            active_cast=['沈知韫'],
            category='C',
            prose_text='徐志北内射沈知韫。',
        )
        self.assertEqual(st['intimate']['host_phys']['climax'], 0)
        self.assertEqual(st['intimate']['host_phys']['release_count'], 1)
        self.assertGreaterEqual(st['intimate']['host_phys']['refractory'], 1)

    def test_08_dual_track_xp_skills_plan_a_and_b(self):
        # 1. Passive costs calibrated to 20/50/90/150
        tiers = sp.passive_levels(self.root)
        self.assertEqual([t['cost'] for t in tiers], [0, 20, 50, 90, 150])

        # 2. Unlock global host skills via WAL service route (4 refined skills: biz_mastery, stealth_cover, social_insight, vitality_pacing)
        import shutil
        (self.root / 'txt文件').mkdir(exist_ok=True)
        shutil.copy2(ROOT / 'txt文件/商业情报目录.json', self.root / 'txt文件/商业情报目录.json')
        st, ly, rc = self._load()
        st['panels']['系统宿主']['经验值'] = 300
        st['panels']['系统宿主']['魅力'] = 70
        st['panels']['系统宿主']['商业嗅觉'] = 46
        st['intel']['held'] = ['INTEL-001']
        st['npc_mind']['沈知韫']['resentment'] = 32
        st['panels']['沈知韫']['被动'] = 'Lv.3'
        self._save(st, ly, rc)

        from flask import Flask
        app = Flask('xp-skills')
        ss.register_story_routes(app, self.root)
        client = app.test_client()

        snap0 = client.get('/api/story/live').get_json()
        self.assertEqual(len(snap0['world']['host_skills']), 4)
        rev = snap0['revision']
        ep = snap0['save_epoch']
        for i, sid in enumerate(('biz_mastery', 'stealth_cover', 'social_insight', 'vitality_pacing'), 1):
            r = client.post(
                '/api/story/skill/unlock',
                headers={'X-Story-Client': '1'},
                json={'request_id': f'sk-{i}', 'base_revision': rev, 'save_epoch': ep, 'skill_id': sid},
            )
            self.assertEqual(r.status_code, 200, r.get_json())
            j = r.get_json()
            self.assertEqual(j['receipt'].get('charm_gain'), 0)
            rev = j['snapshot']['revision']

        # Unlocking global host skills consumes EXP without injecting Charm
        st_ch, _, _ = self._load()
        self.assertEqual(st_ch['panels']['系统宿主']['魅力'], 70)

        # Legacy save migration: biz_radar + biz_leverage_plus normalize & deduplicate into biz_mastery
        self.assertEqual(
            save_store.normalize_host_skills(['biz_radar', 'biz_leverage_plus', 'stealth_cover', 'biz_mastery']),
            ['biz_mastery', 'stealth_cover'],
        )

        # biz_mastery lowers arming threshold from 60 to 45 -> biz=46 succeeds!
        snap1 = client.get('/api/story/live').get_json()
        self.assertEqual(snap1['world']['intel']['leverage_min_biz'], 45)
        r_arm = client.post(
            '/api/story/intel/leverage',
            headers={'X-Story-Client': '1'},
            json={'request_id': 'arm-46', 'base_revision': snap1['revision'], 'save_epoch': snap1['save_epoch'], 'action': 'arm', 'intel_id': 'INTEL-001'},
        )
        self.assertEqual(r_arm.status_code, 200, r_arm.get_json())

        # biz_mastery boosts HOST_09 biz (+2 extra) and track3 pts/exp (+15%) when biz < 80
        res_h = ic.process_host_system([ic._event_tag('HOST_09')], {}, str(self.root / rr.FILES[0]), host_skills=['biz_mastery'])
        self.assertGreaterEqual(res_h.get('商业嗅觉', 0), 46 + 6)

        # biz_mastery anti-dead-end: when biz >= 80, converts extra biz into +3 pts / +3 exp
        st_hi, ly_hi, rc_hi = self._load()
        st_hi['panels']['系统宿主']['商业嗅觉'] = 85
        st_hi['panels']['系统宿主']['积分'] = 0
        st_hi['panels']['系统宿主']['经验值'] = 0
        self._save(st_hi, ly_hi, rc_hi)
        res_base_hi = ic.process_host_system([ic._event_tag('HOST_09')], {}, str(self.root / rr.FILES[0]), host_skills=[])
        res_mas_hi = ic.process_host_system([ic._event_tag('HOST_09')], {}, str(self.root / rr.FILES[0]), host_skills=['biz_mastery'])
        self.assertGreaterEqual(res_mas_hi['积分'], res_base_hi['积分'] + 4)
        self.assertGreaterEqual(res_mas_hi['经验值'], res_base_hi['经验值'] + 4)
        self.assertEqual(res_mas_hi['商业嗅觉'], res_base_hi['商业嗅觉'])

        # social_insight heals resentment +50% (base 20 -> 30)
        st_m, _, _ = self._load()
        sp.advance_npc_mind(
            st_m, {}, active_cast=['沈知韫'], action_category='A',
            events={'affection_events': {'沈知韫': [ic._event_tag('AFFECTION_10')]}, 'shame_events': {}, 'ds_events': {}, 'host_events': []},
            engine=ic,
        )
        self.assertEqual(st_m['npc_mind']['沈知韫']['resentment'], 2)

        # social_insight surfaces 局势斡旋研判 warning in qualitative brief
        mem_txt = (self.root / save_store.RENDERED_MEMORY_PATH).read_text(encoding='utf-8')
        v_now = ir.view(rr.RoundStore(self.root), _files_snapshot(self.root))
        v_now['npc_mind'] = {'沈知韫': {'resentment': 32}}
        brief = sc.compile_state_qualitative_brief(v_now, mem_txt)
        self.assertIn('局势斡旋', brief)

        # vitality_pacing does NOT buff heroine DS_12 nap (+15 only), and waives host repeat-release +3 penalty / reduces cost -2 / caps refractory at 1
        st_vp = save_store.default_state()
        st_vp['mechanics']['host_skills'] = ['vitality_pacing']
        st_vp['intimate']['scene_active'] = True
        st_vp['intimate']['host_phys']['vigor'] = 80
        st_vp['intimate']['host_phys']['session_releases'] = 1
        st_vp['intimate']['host_phys']['climax'] = 90
        ic.advance_intimate_state(
            st_vp,
            {'shame_events': {'沈知韫': [ic._event_tag('SHAME_05')]}, 'ds_events': {}},
            active_cast=['沈知韫'],
            category='C',
            prose_text='徐志北轻吻沈知韫的锁骨。徐志北内射沈知韫。',
        )
        # C tier vigor drain 7 + release cost (base 12 - 2 = 10, no +3 penalty) -> 80 - 17 = 63; refractory capped at 1
        self.assertEqual(st_vp['intimate']['host_phys']['vigor'], 63)
        self.assertEqual(st_vp['intimate']['host_phys']['refractory'], 1)

        # vitality_pacing must NOT buff heroine DS_12 nap (+15 only, no +10 reverse heal)
        st_nap, ly_nap, rc_nap = self._load()
        st_nap['panels']['沈知韫']['体力'] = 50
        st_nap['mechanics']['host_skills'] = ['vitality_pacing']
        self._save(st_nap, ly_nap, rc_nap)
        mem_file_str = str(self.root / rr.FILES[0])
        res_nap = ic.process_desire_stamina_system(
            {'沈知韫': [ic._event_tag('DS_12')]}, mem_file_str, nap_bonus=0,
        )
        self.assertEqual(res_nap['沈知韫']['体力'], 65)

        # stealth_cover owns non-witness vigilance -25% (moved out of Lv.4 passive)
        def _vig_base():
            return {
                '位置': '徐家主宅',
                '目标': {
                    '沈知韫': {'警惕': 0, '发现': 0, '发现几率': 0, '动因': ''},
                    '苏婉青': {'警惕': 0, '发现': 0, '发现几率': 0, '动因': ''},
                    '徐念薇': {'警惕': 0, '发现': 0, '发现几率': 0, '动因': ''},
                    '徐志北': {'警惕': 0, '发现': 0, '发现几率': 0, '动因': ''},
                },
            }
        v_lv4_only = _vig_base()
        ic._apply_vigilance_tags(
            v_lv4_only, {'沈知韫': [ic._event_tag('VIGILANCE_03')]},
            active_cast=['沈知韫', '徐承邺'], host_skills=[], heroine_passives={'沈知韫': 4},
        )
        v_stealth = _vig_base()
        ic._apply_vigilance_tags(
            v_stealth, {'沈知韫': [ic._event_tag('VIGILANCE_03')]},
            active_cast=['沈知韫', '徐承邺'], host_skills=['stealth_cover'], heroine_passives={'沈知韫': 0},
        )
        self.assertEqual(v_lv4_only['目标']['沈知韫']['警惕'], 10)
        self.assertEqual(v_stealth['目标']['沈知韫']['警惕'], 8)

    def test_r2_r8_r9_physiology_cycle_wetness_session_releases_and_inter_heroine(self):
        import injection_core as ic
        import save_store

        # R2a: physiology_cycle_info matches fertile phase & yields 1.25x wetness on fertile day
        fertile_day = next(d for d in range(1, 15) if ic.determine_cycle_phase('沈知韫', d) == '危险期')
        normal_day = next(d for d in range(1, 15) if ic.determine_cycle_phase('沈知韫', d) == '常规期')
        cinfo_f = ic.physiology_cycle_info(fertile_day)
        self.assertEqual(cinfo_f['沈知韫']['phase'], '危险期')
        self.assertEqual(ic.physiology_cycle_info(normal_day)['沈知韫']['phase'], '常规期')

        def _run_wet(day, ds_tags, *, scene_active=True, des=80):
            st = save_store.default_state()
            st['panels']['沈知韫']['欲望'] = des
            st['panels']['沈知韫']['羞耻'] = 40
            st['intimate']['scene_active'] = scene_active
            st['intimate']['wetness']['沈知韫'] = 30
            ic.advance_intimate_state(
                st,
                {'shame_events': {}, 'ds_events': {'沈知韫': ds_tags} if ds_tags else {}},
                active_cast=['沈知韫'],
                physiology_map=ic.physiology_cycle_info(day),
                prose_text='徐志北轻吻沈知韫的锁骨。' if scene_active else '',
            )
            return st['intimate']['wetness']['沈知韫']

        wet_fertile = _run_wet(fertile_day, [])
        wet_normal = _run_wet(normal_day, [])
        self.assertGreater(wet_fertile, wet_normal)

        # R2b: DS_14 (高潮_轻度累积) must NOT trigger +22 climax spike; DS_17 (触发高潮_绝顶清算) does
        wet_ds14 = _run_wet(normal_day, ['高潮_轻度累积'])
        wet_ds17 = _run_wet(normal_day, ['触发高潮_绝顶清算'])
        self.assertGreaterEqual(wet_ds17 - wet_ds14, 15)

        # R2c: Non-intimate high-desire without acts/DS/buff must NOT gain wetness and must decay
        wet_non_int = _run_wet(normal_day, [], scene_active=False, des=85)
        self.assertLess(wet_non_int, 30)

        # R8: session_releases resets on location_changed even when lifetime release_count >= 1
        st_rel = save_store.default_state()
        st_rel['intimate']['scene_active'] = True
        st_rel['intimate']['host_phys']['release_count'] = 3
        st_rel['intimate']['host_phys']['session_releases'] = 1
        st_rel['intimate']['host_phys']['vigor'] = 80
        # Turn 1: move to new location -> resets session_releases to 0
        ic.advance_intimate_state(
            st_rel,
            {'shame_events': {}, 'ds_events': {}},
            active_cast=['沈知韫'],
            location_changed=True,
            physiology_map=ic.physiology_cycle_info(normal_day),
            prose_text='',
        )
        self.assertEqual(st_rel['intimate']['host_phys']['session_releases'], 0)
        # Turn 2: first release in new intimate scene incurs base vigor (12, not +3) & raw_ref=1 despite release_count=3
        st_rel['intimate']['scene_active'] = True
        st_rel['intimate']['host_phys']['vigor'] = 80
        ic.advance_intimate_state(
            st_rel,
            {'shame_events': {}, 'ds_events': {}},
            scene_state={'intimate_active': True, 'host_release': True},
            active_cast=['沈知韫'],
            location_changed=False,
            physiology_map=ic.physiology_cycle_info(normal_day),
            prose_text='徐志北轻吻沈知韫的锁骨。徐志北内射沈知韫。',
            category='C',
        )
        self.assertEqual(st_rel['intimate']['host_phys']['session_releases'], 1)
        self.assertEqual(st_rel['intimate']['host_phys']['refractory'], 1)
        self.assertEqual(st_rel['intimate']['host_phys']['vigor'], 61)  # 80 - 7(C) - 12(base release, not +3)

        # R9a: inter_heroine >= 2 grants extra -1 shame on active C
        mem_s = self.root / '存档' / '全局记忆库.txt'
        st_s, ly_s, _ = save_store.load_bundle(self.root)
        st_s['panels']['沈知韫']['羞耻'] = 60
        st_s['panels']['沈知韫']['堕落'] = 20
        st_s['panels']['沈知韫']['好感'] = 75
        st_s['panels']['沈知韫']['体力'] = 80
        st_s['panels']['沈知韫']['被动'] = 0
        save_store.save_bundle(self.root, st_s, ly_s)
        sh_base = ic.process_shame_system(
            {'沈知韫': ['C烈度_轻度']},
            str(mem_s),
            inter_heroine_active=False,
        )['沈知韫']
        sh_ih = ic.process_shame_system(
            {'沈知韫': ['C烈度_轻度']},
            str(mem_s),
            inter_heroine_active=True,
        )['沈知韫']
        self.assertEqual(sh_ih, sh_base - 1)

        # R9b: inter_heroine >= 2 lowers stealth_alert noise threshold from 60 to 50
        st_noise = save_store.default_state()
        st_noise['intimate']['scene_active'] = True
        st_noise['intimate']['privacy'] = 'thin_wall'
        st_noise['intimate']['present_actors'] = ['沈知韫']
        st_noise['intimate']['noise_risk'] = 42
        st_noise['intimate']['inter_heroine'] = {'徐念薇->沈知韫': 2}
        meta_noise = ic.advance_intimate_state(
            st_noise,
            {'shame_events': {'沈知韫': ['C烈度_中度']}, 'ds_events': {}},
            active_cast=['沈知韫'],
            building_cast=['沈知韫', '徐念薇'],
            physiology_map=ic.physiology_cycle_info(normal_day),
            prose_text='徐志北轻吻沈知韫的锁骨。',
        )
        self.assertGreaterEqual(st_noise['intimate']['noise_risk'], 50)
        self.assertLess(st_noise['intimate']['noise_risk'], 60)
        self.assertTrue(meta_noise.get('stealth_alert'))

    def test_10_climax_gating_and_daily_ds04_guard(self):
        # 1. Turn 1 daily Option B slip accident (DS_01 + stray DS_04, no SHAME_02+, no body_acts):
        #    MUST NOT enter intimate scene_active, MUST NOT drain vigor, MUST keep climax == 0.
        st1 = save_store.default_state()
        ic.advance_intimate_state(
            st1,
            {'shame_events': {}, 'ds_events': {'沈知韫': ['刺激_视觉', '刺激_物理']}, 'host_events': []},
            active_cast=['沈知韫'],
            category='B',
            prose_text='她脚踝一崴滑开半侧肩线，停在将撞未撞的临界半拍。',
        )
        self.assertFalse(st1['intimate']['scene_active'])
        self.assertEqual(st1['intimate']['session_beats'], 0)
        self.assertEqual(st1['intimate']['host_phys']['climax'], 0)
        self.assertEqual(st1['intimate']['host_phys']['vigor'], 100)
        self.assertGreater(st1['intimate']['host_phys']['desire'], 0)

        # 2. Light tease (SHAME_01) inside active scene without body_acts: desire rises, climax stays 0
        st2 = save_store.default_state()
        st2['intimate']['scene_active'] = True
        st2['intimate']['host_phys']['desire'] = 40
        ic.advance_intimate_state(
            st2,
            {'shame_events': {'沈知韫': ['C烈度_轻度']}, 'ds_events': {}, 'host_events': []},
            active_cast=['沈知韫'],
            category='C',
        )
        self.assertEqual(st2['intimate']['host_phys']['climax'], 0)

        # 3. Mid intimate (SHAME_02) without male direct stim: 0 when desire<50, gentle +1 (cap 25) when desire>=50
        st3_low = save_store.default_state()
        st3_low['intimate']['scene_active'] = True
        st3_low['intimate']['host_phys']['desire'] = 10
        ic.advance_intimate_state(
            st3_low,
            {'shame_events': {'沈知韫': ['C烈度_中度']}, 'ds_events': {}, 'host_events': []},
            active_cast=['沈知韫'],
            category='B',
        )
        self.assertEqual(st3_low['intimate']['host_phys']['climax'], 0)

        st3_warm = save_store.default_state()
        st3_warm['intimate']['scene_active'] = True
        st3_warm['intimate']['host_phys']['desire'] = 50
        ic.advance_intimate_state(
            st3_warm,
            {'shame_events': {'沈知韫': ['C烈度_中度']}, 'ds_events': {}, 'host_events': []},
            active_cast=['沈知韫'],
            category='B',
            prose_text='徐志北低头轻吻沈知韫的锁骨。',
        )
        self.assertGreaterEqual(st3_warm['intimate']['host_phys']['climax'], 1)
        self.assertLessEqual(st3_warm['intimate']['host_phys']['climax'], 3)

        # 4. One-way deep fondling vs direct male service vs heavy core intercourse (anti-premature-climax curve)
        st4_oneway = save_store.default_state()
        st4_oneway['intimate']['scene_active'] = True
        st4_oneway['intimate']['host_phys']['desire'] = 70
        ic.advance_intimate_state(
            st4_oneway,
            {'shame_events': {'沈知韫': ['C烈度_深度']}, 'ds_events': {}, 'host_events': []},
            active_cast=['沈知韫'],
            category='C',
            prose_text='徐志北低头轻吻沈知韫的锁骨，掌心缓缓揉捏着她的双乳，又抚过她黑丝脚踝。',
        )
        # Heroine body_dev STILL grows on chest/foot, while protagonist climax stays <= 3 (no premature climax!)
        self.assertGreater(st4_oneway['intimate']['body_dev']['沈知韫']['chest'], 0)
        self.assertLessEqual(st4_oneway['intimate']['host_phys']['climax'], 3)

        st4_service = save_store.default_state()
        st4_service['intimate']['scene_active'] = True
        st4_service['intimate']['host_phys']['desire'] = 60
        ic.advance_intimate_state(
            st4_service,
            {'shame_events': {'沈知韫': ['C烈度_深度']}, 'ds_events': {}, 'host_events': []},
            active_cast=['沈知韫'],
            category='C',
            prose_text='沈知韫红着眼眶俯下身，纤手握住徐志北滚烫的肉棒缓缓套弄，湿软唇瓣含住龟头轻轻吮吸。',
        )
        self.assertGreaterEqual(st4_service['intimate']['host_phys']['climax'], 10)
        self.assertLessEqual(st4_service['intimate']['host_phys']['climax'], 16)

        st4_heavy = save_store.default_state()
        st4_heavy['intimate']['scene_active'] = True
        st4_heavy['intimate']['host_phys']['desire'] = 60
        ic.advance_intimate_state(
            st4_heavy,
            {'shame_events': {'沈知韫': ['C烈度_重度']}, 'ds_events': {}, 'host_events': []},
            active_cast=['沈知韫'],
            category='C',
            body_acts={'沈知韫': ['core']},
            prose_text='徐志北深深插入沈知韫体内。',
        )
        self.assertGreaterEqual(st4_heavy['intimate']['host_phys']['climax'], 15)
        self.assertLessEqual(st4_heavy['intimate']['host_phys']['climax'], 24)
        self.assertGreater(st4_heavy['intimate']['host_phys']['climax'], st4_service['intimate']['host_phys']['climax'])
        self.assertGreater(st4_service['intimate']['host_phys']['climax'], st4_oneway['intimate']['host_phys']['climax'])

        # 5. Stage 2 static spec includes anti-false-DS_04 and disheveled shoulder-slip guidance within 12K budget
        mem_txt = (self.root / save_store.RENDERED_MEMORY_PATH).read_text(encoding='utf-8')
        store = rr.RoundStore(self.root)
        v = ir.view(store, _files_snapshot(self.root))
        spec = sc.build_settlement_spec(
            self.root, v, {}, '测试', {}, None, '', {}, {}, mem_txt, {}, {}, ''
        )
        sys_p = spec['system_prompt']
        self.assertIn('礼仪扶人禁', sys_p)
        self.assertIn('disheveled(滑肩/散乱)', sys_p)
        self.assertLess(len(sys_p), 12000)

    def test_11_forensic_seq7_daily_boundary_and_anti_premature_endurance(self):
        # 1. Forensic SEQ 7 replay: fixed B polite mother-son care ("挪藤椅 + 拢披肩 + 发夹勾袖扣")
        #    Even if Stage 2 erroneously emits DS_04 + SHAME_19 + AFFECTION_12, sanitizer silently strips all 3!
        mock_files = _files_snapshot(self.root)
        raw_action = 'B. 10体力·礼仪接触 — 起身把藤椅挪到避风处，替她把滑落的披肩拢回肩上，指尖不小心擦过鬓角发夹勾住了袖扣。'
        settle_seq7 = {
            'operation': None,
            'handoff': '',
            'checks': {},
            'resolution': {
                'category': 'B',
                'events': [
                    {'group': 'ds_events', 'target': '沈知韫', 'tags': ['刺激_物理'], 'evidence': '替她把滑落的披肩拢回肩上，袖扣不慎勾住鬓角珍珠发夹'},
                    {'group': 'shame_events', 'target': '沈知韫', 'tags': ['心理破冰_暧昧试探'], 'evidence': '她耳根微红别过脸去，轻声道谢说不必麻烦'},
                    {'group': 'affection_events', 'target': '沈知韫', 'tags': ['欲拒还迎_嘴硬心软'], 'evidence': '嘴上说着不必麻烦，却也没有推开帮忙拢披肩的手'},
                ],
            },
        }
        cleaned = ir._sanitize_settlement_mechanical_noise(
            settle_seq7, {'action': raw_action}, mock_files, self.root, raw_input=raw_action
        )
        self.assertEqual(settle_seq7['resolution']['events'], [])
        self.assertTrue(any('dropped_刺激_物理_on_B' in c for c in cleaned), cleaned)
        self.assertTrue(any('dropped_心理破冰_暧昧试探_on_B' in c for c in cleaned), cleaned)
        self.assertTrue(any('dropped_orphan_欲拒还迎_嘴硬心软_on_B' in c for c in cleaned), cleaned)

        # Daily A turn strips DS_04 unconditionally, while preserving explicit-flirt SHAME_19
        settle_daily_a = {
            'operation': None,
            'resolution': {
                'category': 'A',
                'events': [
                    {'group': 'shame_events', 'target': '沈知韫', 'tags': ['心理破冰_暧昧试探'], 'evidence': '暧昧低语逗得她耳根发红'},
                    {'group': 'ds_events', 'target': '沈知韫', 'tags': ['刺激_物理'], 'evidence': '贴身递过茶杯'},
                ],
            },
        }
        ir._sanitize_settlement_mechanical_noise(
            settle_daily_a, {'action': '陪她喝茶聊天'}, mock_files, self.root, raw_input='陪她喝茶聊天'
        )
        self.assertEqual(len(settle_daily_a['resolution']['events']), 1)
        self.assertEqual(settle_daily_a['resolution']['events'][0]['tags'], ['心理破冰_暧昧试探'])

        # Pure polite daily A turn (no explicit flirt/erotic slip) still strips SHAME_19
        settle_daily_a_polite = {
            'operation': None,
            'resolution': {
                'category': 'A',
                'events': [
                    {'group': 'shame_events', 'target': '沈知韫', 'tags': ['心理破冰_暧昧试探'], 'evidence': '礼貌递过热茶问候近况'},
                ],
            },
        }
        ir._sanitize_settlement_mechanical_noise(
            settle_daily_a_polite, {'action': '陪她喝茶聊天'}, mock_files, self.root, raw_input='陪她喝茶聊天'
        )
        self.assertEqual(settle_daily_a_polite['resolution']['events'], [])

        # Legitimate flirt B turn (explicit 轻吻/耳边低语/摩挲) preserves tags!
        settle_flirt_b = {
            'operation': None,
            'resolution': {
                'category': 'B',
                'events': [
                    {'group': 'shame_events', 'target': '沈知韫', 'tags': ['心理破冰_暧昧试探'], 'evidence': '俯身在她耳边低语暧昧挑逗'},
                    {'group': 'ds_events', 'target': '沈知韫', 'tags': ['刺激_物理'], 'evidence': '指腹摩挲着她微颤的腰窝'},
                ],
            },
        }
        ir._sanitize_settlement_mechanical_noise(
            settle_flirt_b, {'action': '俯身耳边低语并轻抚腰侧'}, mock_files, self.root, raw_input='俯身耳边低语并轻抚腰侧'
        )
        self.assertEqual(len(settle_flirt_b['resolution']['events']), 2)

        # 2. Multi-turn anti-premature-climax endurance verification:
        # 2a. 8 consecutive turns of one-way fondling her chest/collarbone/foot NEVER exceeds climax 40
        st_fondle = save_store.default_state()
        st_fondle['intimate']['scene_active'] = True
        st_fondle['intimate']['host_phys']['desire'] = 90
        for _ in range(8):
            ic.advance_intimate_state(
                st_fondle,
                {'shame_events': {'沈知韫': ['C烈度_深度']}, 'ds_events': {}, 'host_events': []},
                active_cast=['沈知韫'],
                category='C',
                prose_text='徐志北埋首轻吻沈知韫的锁骨，掌心缓缓揉捏她的双乳，指尖沿着她的黑丝脚踝一路轻揉。',
            )
        self.assertLessEqual(st_fondle['intimate']['host_phys']['climax'], 40)

        # 2b. Mid-session A-tier edging pause drops climax by -12 inside active intimate scene
        before_pause = st_fondle['intimate']['host_phys']['climax']
        st_fondle['intimate']['host_phys']['climax'] = max(before_pause, 30)
        ic.advance_intimate_state(
            st_fondle,
            {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            active_cast=['沈知韫'],
            category='A',
            prose_text='徐志北放缓呼吸，轻吻沈知韫的锁骨以平复躁动。',
        )
        self.assertEqual(st_fondle['intimate']['host_phys']['climax'], max(0, max(before_pause, 30) - 12))

        # 2c. Direct oral/hand service takes 7-9 turns from 0 -> 100
        st_svc = save_store.default_state()
        st_svc['intimate']['scene_active'] = True
        st_svc['intimate']['host_phys']['desire'] = 60
        svc_turns = 0
        while st_svc['intimate']['host_phys']['climax'] < 100 and svc_turns < 15:
            svc_turns += 1
            ic.advance_intimate_state(
                st_svc,
                {'shame_events': {'沈知韫': ['C烈度_深度']}, 'ds_events': {}, 'host_events': []},
                active_cast=['沈知韫'],
                category='C',
                prose_text='沈知韫跪坐身前，用口交深喉与纤手套弄徐志北的肉棒。',
            )
        self.assertGreaterEqual(svc_turns, 7)
        self.assertLessEqual(svc_turns, 10)

        # 2d. Heavy core intercourse takes 5-7 turns from 0 -> 100
        st_sex = save_store.default_state()
        st_sex['intimate']['scene_active'] = True
        st_sex['intimate']['host_phys']['desire'] = 60
        st_sex['panels']['沈知韫']['欲望'] = 80
        sex_turns = 0
        while st_sex['intimate']['host_phys']['climax'] < 100 and sex_turns < 15:
            sex_turns += 1
            ic.advance_intimate_state(
                st_sex,
                {'shame_events': {'沈知韫': ['C烈度_重度']}, 'ds_events': {}, 'host_events': []},
                active_cast=['沈知韫'],
                category='C',
                body_acts={'沈知韫': ['core']},
                prose_text='徐志北整根没入沈知韫的湿热深处持续抽插顶弄。',
            )
        self.assertGreaterEqual(sex_turns, 5)
        self.assertLessEqual(sex_turns, 7)

if __name__ == '__main__':
    unittest.main()


