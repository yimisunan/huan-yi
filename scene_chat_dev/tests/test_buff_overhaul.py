"""End-to-end regression suite for the Main/Passive Buff Full-Pipeline Overhaul (P0/P1/P2)."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agy_story_worker as aw
import injection_core as ic
import interaction_runtime as ir
import micro_interaction as mi
import round_runtime as rr
import save_store
import scale_wager as sw
import scene_cluster as scluster
import story_compiler as sc
import story_progression as sp
import story_service as ss
import voice_director as vd
from test_m1_cluster_and_early_reveal import _make_isolated_workspace as _m1_workspace


def _start_ready_service(troot: Path):
    svc = ss.StoryService(troot)
    svc.start()
    with svc.store._locked():
        files = svc.store._files()
        seg = ir.segment(troot, files)
        if seg:
            tot = len(seg.get('messages') or [])
            ir.update_playback(svc.store, seg, tot, False, allow_catchup=True)
            ir.update_playback(svc.store, seg, tot, True)
    return svc


def _bootstrap_workspace(troot: Path):
    """Create a valid isolated workspace with an active playable segment."""
    ws = _m1_workspace(troot)
    st, ly, recent = save_store.load_bundle(ws)
    st['runtime']['clock'] = {'day': 2, 'time': '20:00'}
    st['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '居家'}
    st['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '客厅'}
    st['presence']['苏婉青'] = {'location': '徐家主宅', 'reason': '客厅'}
    st['presence']['徐念薇'] = {'location': '工作室', 'reason': '画室'}
    st['panels']['系统宿主'].update({'体力': 100, '积分': 300, '经验值': 200, '商业嗅觉': 35, '魅力': 82})
    st['panels']['沈知韫'].update({'好感': 72, '羞耻': 68, '堕落': 30, '欲望': 55, '高潮': 20, '体力': 85, '被动': 'Lv.2'})
    st['panels']['苏婉青'].update({'好感': 70, '羞耻': 65, '堕落': 25, '欲望': 40, '高潮': 10, '体力': 80, '被动': 'Lv.2'})
    st['intimate']['present_actors'] = ['沈知韫', '苏婉青']
    st['intimate']['privacy'] = 'semi_open'
    save_store.save_bundle(ws, st, ly, recent)
    return ws, st, ly, recent


class BuffOverhaulTests(unittest.TestCase):
    # ------------------------------------------------------------------
    # P0-1: effective_state forwards shop (clear_room / secret_parcel / DYN-* dedup)
    # ------------------------------------------------------------------
    def test_01_effective_state_forwards_shop_concierge_and_dyn_catalog(self):
        with tempfile.TemporaryDirectory(prefix='tmp_buff_p01-') as tmp:
            troot, st, ly, recent = _bootstrap_workspace(Path(tmp))
            st['shop']['concierge_services']['active_clear_room'] = {'location': '徐家主宅', 'turns': 2}
            st['shop']['concierge_services']['pending_parcel'] = {
                '沈知韫': {'item_id': 'W-01', 'item_name': '墨丝暗纹睡裙', 'sent_day': 2},
            }
            st['shop']['dynamic_catalog'] = [{
                'id': 'DYN-001', 'name': '定制夜雾香膏', 'shelf': 'abyss', 'grade': 'T2',
                'category': 'sensual', 'usage_mode': 'consumable_target', 'price': 36, 'desc': '定制香气',
                'system_effect': 'buff:夜雾催热:2:L2:sensual:actor:淡雅夜雾令人心神微荡',
            }]
            save_store.save_bundle(troot, st, ly, recent)

            svc = _start_ready_service(troot)
            epoch = svc._save_epoch()
            files_s = svc.store._files()
            rev = rr._revision(files_s)
            seg_id = (ir.segment(troot, files_s) or {}).get('id', 'seg-0001')
            created = svc.create({
                'request_id': 'req-shop-fwd',
                'entry_mode': ir.MODE,
                'base_revision': rev,
                'save_epoch': epoch,
                'action': '【商城定制】想要一款新的暗香道具，并观察沈知韫',
                'selection': {'segment_id': seg_id, 'option_id': 'CUSTOM'},
            })
            task_id = created['task']['request_id']
            claimed = svc.claim({'worker_id': 'worker-1'})
            mat = svc.material(task_id, {
                'lease': claimed['task']['lease'], 'chat_id': 'c-buff-1',
                'participant_id': 'p-buff-1', 'protocol_mode': 'dual_stream_v2',
            })
            z2 = mat['input_text']
            self.assertIn('黑卡清场掩护生效中', z2)
            self.assertIn('私密匿名包裹已送抵', z2)
            s2_user = mat['settlement_spec'].get('user_context')
            if isinstance(s2_user, str):
                s2_user = json.loads(s2_user)
            self.assertTrue(s2_user.get('clear_room_active'))
            self.assertIn('定制夜雾香膏', s2_user.get('shop_existing_names') or [])

    # ------------------------------------------------------------------
    # P0-2: state persistence, errand phase, specializations.used, host_laws, overnight, zone_imprint/clear_room decay
    # ------------------------------------------------------------------
    def test_02_save_store_roundtrip_and_state_bugfixes(self):
        st = save_store.default_state()
        # 1) specializations.used preserved for equipped
        st['mechanics']['specializations'] = {'owned': ['hold'], 'equipped': 'hold', 'used': True}
        st['mechanics']['host_law_vigor_day'] = 3
        st['buffs']['actors']['沈知韫'] = [{
            'name': '身理背叛', 'effect_id': 'sensory', 'domain': 'sensual', 'tier': 'L3',
            'turns': 3, 'modifier': 'aphrodisiac_potent', 'covert_source': True, 'effect': '躯体背叛',
        }]
        st['buffs']['host'] = [{
            'name': '助理代办', 'effect_id': 'errand', 'domain': 'proxy', 'tier': 'L1',
            'turns': 2, 'phase': 'accepted', 'effect': '代办跑腿',
        }]
        st['items']['active'] = [{
            'id': 'ITEM-001', 'name': '改制暗震戒', 'type': '永久性', 'category': 'sensual',
            'grade': 'T2', 'usage_mode': 'reusable_tool', 'desc': '改制戒', 'quantity': 1,
            'status': '仓库中', 'system_effect': 'buff:改制暗震:2:L2:sensual:actor:贴身隐秘震颤',
            'buff_modifier': 'remote_vibe', 'buff_washable': True,
        }]
        st['just_expired_buffs'] = [{
            'scope': 'actor', 'target': '沈知韫', 'name': '隔空共感', 'domain': 'sensual',
            'tier': 'L2', 'modifier': 'remote_vibe', 'reason': 'natural', 'effect': '暗震停歇',
        }]
        norm = save_store.normalize_state(st)
        self.assertTrue(norm['mechanics']['specializations'].get('used'))
        self.assertEqual(norm['mechanics'].get('host_law_vigor_day'), 3)
        self.assertEqual(norm['buffs']['actors']['沈知韫'][0].get('modifier'), 'aphrodisiac_potent')
        self.assertTrue(norm['buffs']['actors']['沈知韫'][0].get('covert_source'))
        self.assertEqual(norm['buffs']['host'][0].get('phase'), 'accepted')
        self.assertEqual(norm['items']['active'][0].get('buff_modifier'), 'remote_vibe')
        self.assertTrue(norm['items']['active'][0].get('buff_washable'))
        self.assertEqual(norm['just_expired_buffs'][0].get('modifier'), 'remote_vibe')
        self.assertEqual(norm['just_expired_buffs'][0].get('reason'), 'natural')

        # 2) _advance_item_choices sets errand phase='accepted' and doesn't repeat note on round 2
        st_err = save_store.default_state()
        st_err['buffs']['host'] = [{
            'name': '助理代办', 'effect_id': 'errand', 'domain': 'proxy', 'tier': 'L1',
            'turns': 3, 'phase': 'ordered', 'effect': '跑腿协调',
        }]
        notes1, notes2 = [], []
        sp._advance_item_choices(st_err, [], '去客厅看看', [], notes1)
        self.assertEqual(st_err['buffs']['host'][0].get('phase'), 'accepted')
        self.assertEqual(len(notes1), 1)
        st_err = save_store.normalize_state(st_err)
        self.assertEqual(st_err['buffs']['host'][0].get('phase'), 'accepted')
        sp._advance_item_choices(st_err, [], '继续聊天', [], notes2)
        self.assertEqual(len(notes2), 0)

        # 3) host_laws _target_item_result requires prose verification
        hl_item = {
            'id': 'ITEM-010', 'name': '墨玉养息扳指', 'usage_mode': 'reusable_tool',
            'system_effect': 'host_cap:stamina:10:随身佩戴温润养息',
        }
        res_empty = sp._target_item_result(ic, {'code': 'use_item', 'item_id': 'ITEM-010', 'target': '徐志北'}, hl_item, [{'kind': 'narration', 'text': '你只是喝了口白开水。'}], ['沈知韫'], [])
        self.assertIsNotNone(res_empty)
        self.assertEqual(res_empty['result'], 'unconfirmed')
        res_ok = sp._target_item_result(ic, {'code': 'use_item', 'item_id': 'ITEM-010', 'target': '徐志北'}, hl_item, [{'kind': 'action', 'text': '我轻摩墨玉养息扳指，暗自调息稳住气息。'}], ['沈知韫'], [])
        self.assertIsNone(res_ok)

    def test_03_overnight_no_double_tick_and_decay_unification(self):
        # 1) tick_state_buffs skip_decay=True mounts new fluid_lock without ticking existing buffs
        st = save_store.default_state()
        st['buffs']['actors']['沈知韫'] = [{
            'name': '持续_体液锁定', 'effect_id': 'fluid_lock', 'domain': 'physiology',
            'tier': 'L3', 'turns': 20, 'decay_mode': 'global_turn', 'effect': '仅有效重启拍倍率输入下限 72',
        }]
        ic.tick_state_buffs(
            st,
            shame_events={'苏婉青': [ic._event_tag('SHAME_06')]},
            present_actors=['沈知韫', '苏婉青'],
            new_clock={'day': 2, 'time': '23:50'},
            overnight=False,
            skip_decay=True,
        )
        # Pre-existing Shen stays at 20 until overnight ticks it by -6 -> 14 (NOT 13!)
        self.assertEqual(st['buffs']['actors']['沈知韫'][0]['turns'], 20)
        su_fl = st['buffs']['actors']['苏婉青'][0]
        self.assertEqual(su_fl['turns'], 24)
        preserve = {('actor', '苏婉青', save_store.buff_source_key(su_fl))}
        ic.tick_state_buffs(
            st, shame_events=None, present_actors=(),
            new_clock={'day': 3, 'time': '08:00'}, overnight=True,
            preserve_overnight_keys=preserve,
        )
        self.assertEqual(st['buffs']['actors']['沈知韫'][0]['turns'], 14)
        self.assertEqual(st['buffs']['actors']['苏婉青'][0]['turns'], 24)  # bedtime mount preserved on first overnight!

        # 2) zone_imprint & active_clear_room unified decay (1/2/3), daytime rest freeze, off-location clear_room freeze
        st2 = save_store.default_state()
        st2['presence']['徐志北'] = {'location': '公司', 'reason': '外出'}
        st2['mechanics']['abyss_temper']['zone_imprint'] = {'沈知韫': {'zone': 'foot', 'turns': 3}}
        st2['shop']['concierge_services']['active_clear_room'] = {'location': '徐家主宅', 'turns': 3}
        # Daytime REST freezes zone_imprint & clear_room
        ic.advance_intimate_state(
            st2, {}, category='REST', active_cast=['沈知韫'], location='徐家主宅',
            sleep_kind='interrupted', beat_steps=4,
            scene_state={'privacy': 'locked_private', 'present_actors': ['沈知韫']},
        )
        self.assertEqual(st2['mechanics']['abyss_temper']['zone_imprint']['沈知韫']['turns'], 3)
        self.assertEqual(st2['shop']['concierge_services']['active_clear_room']['turns'], 3)
        # Normal action at 公司 freezes clear_room at 徐家主宅; 4-beat seal decrements zone_imprint by 3 (capped at 3)
        st2['mechanics']['abyss_temper']['zone_imprint'] = {'沈知韫': {'zone': 'foot', 'turns': 5}}
        ic.advance_intimate_state(
            st2, {}, category='A', active_cast=['沈知韫'], location='公司',
            sleep_kind='none', beat_steps=4,
            scene_state={'privacy': 'open_public', 'present_actors': ['沈知韫']},
        )
        self.assertEqual(st2['mechanics']['abyss_temper']['zone_imprint']['沈知韫']['turns'], 2)  # 5 - 3 = 2
        self.assertEqual(st2['shop']['concierge_services']['active_clear_room']['turns'], 3)  # off-location frozen!

    def test_04_duplicate_zone_imprint_blocked(self):
        with tempfile.TemporaryDirectory(prefix='tmp_buff_zi-') as tmp:
            troot, st, ly, recent = _bootstrap_workspace(Path(tmp))
            st['intimate']['body_dev']['沈知韫']['foot'] = 60
            save_store.save_bundle(troot, st, ly, recent)
            svc = _start_ready_service(troot)
            ep = svc._save_epoch()
            rev1 = rr._revision(svc.store._files())
            svc.abyss_temper({'request_id': 'zi-1', 'base_revision': rev1, 'save_epoch': ep, 'mode': 'zone_imprint', 'target': '沈知韫', 'zone': 'foot'})
            rev2 = rr._revision(svc.store._files())
            with self.assertRaises(rr.RoundError):
                svc.abyss_temper({'request_id': 'zi-2', 'base_revision': rev2, 'save_epoch': ep, 'mode': 'zone_imprint', 'target': '沈知韫', 'zone': 'foot'})

    # ------------------------------------------------------------------
    # P0-3 & P0-4: cluster free-text item exit, fast cluster Stage 1.5 Voice Director, Turn-N voice preview
    # ------------------------------------------------------------------
    def test_05_cluster_free_text_item_and_custom_shop_exit_skip_stage2(self):
        with tempfile.TemporaryDirectory(prefix='tmp_buff_p04-') as tmp:
            troot, st, ly, recent = _bootstrap_workspace(Path(tmp))
            st['items']['active'] = [{
                'id': 'ITEM-001', 'name': '隐纹温感耳骨扣', 'catalog_id': 'SHOP-043',
                'type': '永久性', 'category': 'sensual', 'grade': 'T1', 'usage_mode': 'reusable_tool',
                'desc': '微温耳骨扣', 'quantity': 1, 'status': '仓库中',
                'system_effect': 'buff:微震暗挑:2:L1:sensual:actor:贴耳微温震颤，半公开轻挑破冰放大瞬时羞潮',
            }]
            save_store.save_bundle(troot, st, ly, recent)
            svc = _start_ready_service(troot)
            ep = svc._save_epoch()

            # A. Free-text active item use MUST NOT skip_stage2
            files1 = svc.store._files()
            rev1 = rr._revision(files1)
            seg1 = (ir.segment(troot, files1) or {}).get('id', 'seg-0001')
            r1 = svc.create({
                'request_id': 'ft-item-1', 'entry_mode': ir.MODE, 'base_revision': rev1, 'save_epoch': ep,
                'action': '我拿出隐纹温感耳骨扣，凑近给沈知韫戴上。',
                'selection': {'segment_id': seg1, 'option_id': 'CUSTOM'},
            })
            st_jobs = svc._read()['jobs']
            self.assertFalse(st_jobs['ft-item-1'].get('skip_stage2'))

        # B. Negated mention / ordinary prose stays in fast cluster skip_stage2
        with tempfile.TemporaryDirectory(prefix='tmp_buff_p04b-') as tmp2:
            troot2, st2, ly2, recent2 = _bootstrap_workspace(Path(tmp2))
            st2['items']['active'] = [{
                'id': 'ITEM-001', 'name': '隐纹温感耳骨扣', 'catalog_id': 'SHOP-043',
                'type': '永久性', 'category': 'sensual', 'grade': 'T1', 'usage_mode': 'reusable_tool',
                'desc': '微温耳骨扣', 'quantity': 1, 'status': '仓库中',
                'system_effect': 'buff:微震暗挑:2:L1:sensual:actor:贴耳微温震颤，半公开轻挑破冰放大瞬时羞潮',
            }]
            save_store.save_bundle(troot2, st2, ly2, recent2)
            svc2 = _start_ready_service(troot2)
            ep2 = svc2._save_epoch()
            files2 = svc2.store._files()
            rev2 = rr._revision(files2)
            seg2 = (ir.segment(troot2, files2) or {}).get('id', 'seg-0001')
            svc2.create({
                'request_id': 'ft-ord-1', 'entry_mode': ir.MODE, 'base_revision': rev2, 'save_epoch': ep2,
                'action': '我没打算拿出隐纹温感耳骨扣，只是给沈知韫倒了杯茶。',
                'selection': {'segment_id': seg2, 'option_id': 'CUSTOM'},
            })
            st_jobs2 = svc2._read()['jobs']
            self.assertTrue(st_jobs2['ft-ord-1'].get('skip_stage2'))

    def test_06_worker_fast_cluster_runs_voice_director_and_service_preserves_scripts(self):
        worker = aw.AgyStoryWorker.__new__(aw.AgyStoryWorker)
        worker.cfg = {
            'primary': {'model_id': 'gemini-4-neon-high', 'turn_timeout_seconds': 30},
            'session': {'policy': 'continuous', 'max_turns': 12},
            'settlement': {},
            'fusion': {},
            'voice_director': {'mode': 'always', 'channel': 'primary', 'model_id': 'gemini-4-neon-high'},
        }
        worker.agy_bin = 'agy'
        worker.stop_event = __import__('threading').Event()
        worker.paused = False
        worker.last_error = ''
        worker.live_meta = {'save_epoch': 'ep1', 'interaction_scope': 'sc1', 'identity': '', 'turn_count': 0, 'dirty': False, 'zone0_sha': 'z0', 'zone1_sha': 'z1'}
        worker.trigger_quota_refresh = lambda **kw: None
        worker.live_meta['identity'] = json.dumps(['ep1', 'sc1', '', 'gemini-4-neon-high', True, aw.compute_project_rules_digest()], ensure_ascii=False)

        class _FakeSession:
            conversation_id = 'conv-vd-1'
            def is_alive(self): return True
            def close(self): pass
            def send_turn(self, prompt, **kw):
                return {
                    'text': '[N] 灯光偏暖。\n[D:沈知韫] 你靠这么近做什么。\n---DECISION---\nPROMPT: 接下来？\nA: 退后\nB: 低声解释\nC: 贴近耳侧',
                    'duration_ms': 12, 'user_ts': 1000, 'assistant_ts': 2000, 'usage': {},
                }
        worker.session = _FakeSession()
        posted = []
        def _fake_http(path, method='GET', body=None, timeout=15):
            posted.append((path, body))
            if path.endswith('/material'):
                return {
                    'delivery_version': 2, 'zone0_sha256': 'z0', 'zone1_sha256': 'z1',
                    'allowed_speakers': ['沈知韫'], 'protagonist_style': 'natural',
                    'skip_stage2': True, 'input_text': '{}', 'delivery': {'version': 2, 'sources': []},
                    'voice_context': {
                        'tier': 'free', 'heroine_model': 's3-pro-free', 'intimate_active': False,
                        'item_tiers': {'沈知韫': {'tier': 'remote_vibe_covert', 'cue': '暗震轻颤'}},
                    },
                    'session_meta': {'zone1_flags': {}, 'injected_refs': [], 'injected_guides': [], 'memory_fps': [], 'state_hashes': {}},
                }
            if path.endswith('/result'):
                return {'task': {'status': 'committed'}, 'beat': {'sequence': 1}}
            return {'ok': True}
        worker._worker_http = _fake_http

        fake_vd_res = {
            'ok': True, 'status': 'ok', 'duration_ms': 50,
            'accepted': {1: '[low voice] 你靠这么近做什么。'},
            'patched_messages': [
                {'kind': 'narration', 'speaker': '', 'text': '灯光偏暖。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你靠这么近做什么。',
                 'voice_script': '[low voice] 你靠这么近做什么。',
                 'voice_scripts': {'free': '[low voice] 你靠这么近做什么。'},
                 'voice_director_polished': True},
            ],
        }
        with mock.patch.object(aw, 'resolve_voice_director_channel', return_value={'ready': True, 'mode': 'always'}), \
             mock.patch.object(aw, 'run_voice_director_pass', return_value=fake_vd_res):
            worker._execute_live_task({'request_id': 'wk-vd-1', 'lease': 'L1', 'save_epoch': 'ep1', 'interaction_scope': 'sc1', 'prefs_epoch': ''})
        res_posts = [b for p, b in posted if p.endswith('/result')]
        self.assertEqual(len(res_posts), 1)
        self.assertIn('voice_scripts', res_posts[0])
        self.assertEqual(res_posts[0]['foreground_messages'][1].get('voice_director_polished'), True)

    def test_07_turn_n_voice_preview_and_keepsake_confront_operation_bugfix(self):
        with tempfile.TemporaryDirectory(prefix='tmp_buff_p03-') as tmp:
            troot, st, ly, recent = _bootstrap_workspace(Path(tmp))
            st['items']['active'] = [{
                'id': 'ITEM-025', 'name': '双生共感秘戒', 'catalog_id': 'SHOP-025',
                'type': '永久性', 'category': 'sensual', 'grade': 'T2', 'usage_mode': 'reusable_tool',
                'desc': '隔空暗震', 'quantity': 1, 'status': '仓库中',
                'system_effect': 'buff:隔空共感:2:L2:sensual:actor:隔空暗震',
            }]
            save_store.save_bundle(troot, st, ly, recent)
            svc = _start_ready_service(troot)
            ep = svc._save_epoch()
            files_v = svc.store._files()
            rev = rr._revision(files_v)
            seg_v = (ir.segment(troot, files_v) or {}).get('id', 'seg-0001')
            created = svc.create({
                'request_id': 'vd-prev-1', 'entry_mode': ir.MODE, 'base_revision': rev, 'save_epoch': ep,
                'action': '我暗中轻捻戒面，启动双生共感秘戒。',
                'selection': {'segment_id': seg_v, 'option_id': 'CUSTOM'},
                'operation': {'code': 'use_item', 'item_id': 'ITEM-025', 'target': '沈知韫'},
            })
            claimed = svc.claim({'worker_id': 'worker-1'})
            mat = svc.material(created['task']['request_id'], {
                'lease': claimed['task']['lease'], 'chat_id': 'c-buff-7',
                'participant_id': 'p-buff-7', 'protocol_mode': 'dual_stream_v2',
            })
            it_tiers = mat['voice_context']['item_tiers']
            self.assertEqual((it_tiers.get('沈知韫') or {}).get('tier'), 'remote_vibe_covert')

    # ------------------------------------------------------------------
    # P1-1 / P1-2: Stage 1 Zone 2 upgrades, Stage 2 user_context, rephrase natural trigger, sanitizer exemption
    # ------------------------------------------------------------------
    def test_08_stage1_zone2_and_stage2_context_upgrades(self):
        st = save_store.default_state()
        st['location'] = '徐家主宅'
        st['cast'] = ['沈知韫', '苏婉青']
        st['intimate']['present_actors'] = ['沈知韫', '苏婉青']
        st['intimate']['privacy'] = 'semi_open'
        st['mechanics']['abyss_temper'] = {'focus_wager_ready': True, 'zone_imprint': {'沈知韫': {'zone': 'foot', 'turns': 2}}}
        st['buffs']['zones'] = [{
            'name': '静默帷幕', 'effect_id': 'silence', 'domain': 'stealth', 'tier': 'L1',
            'turns': 1, 'location': '徐家主宅', 'effect': '压低声响',
        }]
        st['buffs']['host'] = [{
            'name': '视觉盲区', 'effect_id': 'blindspot', 'domain': 'stealth', 'tier': 'L1',
            'turns': 1, 'effect': '视线掩护',
        }]
        st['buffs']['actors']['沈知韫'] = [{
            'name': '身理背叛', 'effect_id': 'sensory', 'domain': 'sensual', 'tier': 'L3',
            'turns': 1, 'modifier': 'aphrodisiac_potent', 'covert_source': True, 'effect': '潮热反差',
        }]
        st['effective_auras'] = {'沈知韫': [{'kind': 'wardrobe_aura', 'name': '真丝吊带', 'level': 1}]}
        st['just_expired_buffs'] = [{
            'scope': 'actor', 'target': '苏婉青', 'name': '隔空共感', 'domain': 'sensual',
            'tier': 'L2', 'modifier': 'remote_vibe', 'reason': 'natural', 'effect': '暗震停歇',
        }]
        brief = sc.compile_state_qualitative_brief(st, '', '', '')
        self.assertIn('房间静默隔音屏障生效中', brief)
        self.assertIn('隔音余效将散', brief)
        self.assertIn('视线死角暗流掩护', brief)
        self.assertIn('心智锚点已武装', brief)
        self.assertIn('身理背叛[官能]（强效·将散·', brief)
        self.assertIn('她尚不知情', brief)
        self.assertIn('身理背叛催化中', brief)
        self.assertIn('织物贴肤 × 感官催化双轨协同', brief)
        self.assertIn('贴身器物震颤停歇或丝带/遮目解除后', brief)
        self.assertNotIn('药劲/催情潮热骤然退散后', brief)

        # _build_free_text_item_hint emits scope-accurate templates
        hint_st = {
            'location': '徐家主宅',
            'items': [
                {'id': 'ITEM-1', 'name': '无声结界薄片', 'usage_mode': 'consumable_target', 'giftable': False,
                 'system_effect': 'buff:静默帷幕:2:L1:stealth:zone:压低声响'},
                {'id': 'ITEM-2', 'name': '玄玉调息吊坠', 'usage_mode': 'reusable_tool', 'giftable': False,
                 'system_effect': 'host_endure:L1:随身贴肤调息，常规行动体力消耗各减一并保底一点'},
            ],
            'deployed_items': [],
        }
        ft_z = sc._build_free_text_item_hint('我捏碎无声结界薄片', hint_st, {}, {'kind': 'action'})
        self.assertEqual(ft_z['candidates'][0]['allowed_ops'][0].get('target_kind'), 'zone')
        ft_h = sc._build_free_text_item_hint('我轻触玄玉调息吊坠调息', hint_st, {}, {'kind': 'action'})
        self.assertEqual(ft_h['candidates'][0]['allowed_ops'][0].get('target_kind'), 'self')

    def test_09_rephrase_natural_trigger_and_sanitizer_exemption(self):
        # SHOP-014 natural probe trigger
        st = save_store.default_state()
        st['buffs']['actors']['沈知韫'] = [{
            'effect_id': 'rephrase', 'name': '真言回顾', 'domain': 'mental', 'tier': 'L2',
            'turns': 2, 'source_item_id': 'ITEM-014', 'effect': '话锋松动',
        }]
        notes = []
        sp._advance_item_choices(st, ['沈知韫'], '我盯住沈知韫的眼睛，逼问她把心里实话说出来。', [], notes)
        self.assertTrue(st['buffs']['actors']['沈知韫'][0].get('spent'))
        self.assertTrue(st['micro_states']['沈知韫']['confusion_debt'])
        self.assertGreaterEqual(st['intimate']['acute_shame']['沈知韫'], 10)

        # SHOP-027 natural smooth-over trigger
        st2 = save_store.default_state()
        st2['npc_mind']['沈知韫']['resentment'] = 18
        st2['vigilance']['目标']['沈知韫'].update({'警惕': 40, '发现': 1})
        st2['buffs']['actors']['沈知韫'] = [{
            'effect_id': 'rephrase', 'name': '覆水回溯', 'domain': 'mental', 'tier': 'L2',
            'turns': 2, 'modifier': 'mist_rewind', 'source_item_id': 'ITEM-027', 'effect': '圆场回溯',
        }]
        sp._advance_item_choices(st2, ['沈知韫'], '我放缓声音替沈知韫圆场，换个说法安抚她。', [], [])
        self.assertTrue(st2['buffs']['actors']['沈知韫'][0].get('spent'))
        self.assertEqual(st2['npc_mind']['沈知韫']['resentment'], 12)
        self.assertEqual(st2['vigilance']['目标']['沈知韫']['警惕'], 32)

        # Sanitizer exempts active remote_vibe target on daily B turn
        with tempfile.TemporaryDirectory(prefix='tmp_buff_san-') as tmp:
            troot, st3, ly3, recent3 = _bootstrap_workspace(Path(tmp))
            st3['buffs']['actors']['沈知韫'] = [{
                'name': '隔空共感', 'effect_id': 'sensory', 'domain': 'sensual', 'tier': 'L2',
                'turns': 2, 'modifier': 'remote_vibe', 'effect': '暗震',
            }]
            save_store.save_bundle(troot, st3, ly3, recent3)
            files3 = rr.RoundStore(troot)._files()
            res_obj = {
                'category': 'B',
                'events': [
                    {'group': 'shame_events', 'target': '沈知韫', 'tags': ['心理破冰_暧昧试探'], 'evidence': '她端着茶杯手指微颤'},
                    {'group': 'affection_events', 'target': '沈知韫', 'tags': ['欲拒还迎_嘴硬心软'], 'evidence': '嘴上冷着声却红了耳尖'},
                ],
            }
            cleaned = ir._sanitize_settlement_mechanical_noise({'resolution': res_obj}, {'action': '给她递了一盏茶'}, files3, troot, raw_input='给她递了一盏茶')
            self.assertEqual(len(res_obj['events']), 2, f'Unexpected drop: {cleaned}')

    # ------------------------------------------------------------------
    # P1-3 / P1-5: scale_wager, micro_interaction, voice_director Track 10
    # ------------------------------------------------------------------
    def test_10_wager_micro_and_voice_director_buff_integration(self):
        # 1) scale_wager vigilance_evade & bold_push buff chips/bonuses
        st = save_store.default_state()
        st['location'] = '徐家主宅'
        st['cast'] = ['沈知韫']
        st['intimate']['present_actors'] = ['沈知韫']
        st['intimate']['privacy'] = 'thin_wall'
        st['vigilance']['目标']['沈知韫']['警惕'] = 60
        base_vig = sw.build_wager_preview(st, action='压低声息贴近试探', selection={'option_id': 'C'})
        st['buffs']['zones'] = [{'name': '静默帷幕', 'effect_id': 'silence', 'domain': 'stealth', 'tier': 'L1', 'turns': 2, 'location': '徐家主宅'}]
        st['shop']['concierge_services']['active_clear_room'] = {'location': '徐家主宅', 'turns': 2}
        boost_vig = sw.build_wager_preview(st, action='压低声息贴近试探', selection={'option_id': 'C'})
        vig_ids = {s['id'] for s in boost_vig['available_stakes']}
        self.assertIn('buff_zone_silence', vig_ids)
        self.assertIn('buff_clear_room', vig_ids)
        self.assertGreater(boost_vig['effective_score'], base_vig['effective_score'])

        st_bp = save_store.default_state()
        st_bp['location'] = '徐家主宅'
        st_bp['cast'] = ['沈知韫']
        st_bp['intimate']['present_actors'] = ['沈知韫']
        st_bp['intimate']['privacy'] = 'locked_private'
        base_bp = sw.build_wager_preview(st_bp, action='强势逼近试探她的底线', selection={'option_id': 'C'})
        st_bp['buffs']['actors']['沈知韫'] = [
            {'name': '隔空共感', 'effect_id': 'sensory', 'domain': 'sensual', 'tier': 'L2', 'turns': 2, 'modifier': 'remote_vibe'},
            {'name': '顺从暗示', 'effect_id': 'sensory', 'domain': 'sensual', 'tier': 'L2', 'turns': 2, 'modifier': 'restraint'},
        ]
        st_bp['mechanics']['abyss_temper']['zone_imprint'] = {'沈知韫': {'zone': 'foot', 'turns': 2}}
        boost_bp = sw.build_wager_preview(st_bp, action='强势逼近试探她的底线', selection={'option_id': 'C'})
        bp_ids = {s['id'] for s in boost_bp['available_stakes']}
        self.assertIn('buff_remote_vibe', bp_ids)
        self.assertIn('buff_restraint', bp_ids)
        self.assertGreater(boost_bp['effective_score'], base_bp['effective_score'])

        # 2) micro_interaction offstage vs in-room isolation
        hints_in = mi.build_hidden_state_hints(st_bp, ['沈知韫'], offstage_phone=False)
        hints_ph = mi.build_hidden_state_hints(st_bp, ['沈知韫'], offstage_phone=True)
        self.assertIn('贴身暗震', hints_in['沈知韫'])
        self.assertIn('腕间轻缚', hints_in['沈知韫'])
        self.assertIn('打字略显停顿', hints_ph['沈知韫'])
        self.assertNotIn('腕间轻缚', hints_ph['沈知韫'])

        # 3) voice_director Track 10 physical acoustics survive sta=30, silent at sta=15, new tiers fire
        panels_vd = {'沈知韫': {'体力': 30}, '苏婉青': {'体力': 80}, '徐念薇': {'体力': 15}}
        buffs_vd = {'actors': {
            '沈知韫': [{'name': '隔空共感', 'turns': 2, 'tier': 'L2', 'domain': 'sensual', 'modifier': 'remote_vibe'}],
            '苏婉青': [{'name': '顺从暗示', 'turns': 2, 'tier': 'L2', 'domain': 'sensual', 'modifier': 'restraint'}],
            '徐念薇': [{'name': '盲视轻颤', 'turns': 2, 'tier': 'L2', 'domain': 'sensual', 'modifier': 'blindfold'}],
        }}
        vt = vd.build_heroine_item_voice_tiers(panels_vd, buffs_vd, {'privacy': 'locked_private'}, ['沈知韫', '苏婉青', '徐念薇'], privacy='locked_private')
        self.assertEqual(vt['沈知韫']['tier'], 'remote_vibe_private')
        self.assertEqual(vt['苏婉青']['tier'], 'restraint_yield')
        self.assertNotIn('徐念薇', vt)  # blackout sta<=15 strictly silent

        # withdrawal_crash fires from just_expired_buffs
        vt_wd = vd.build_heroine_item_voice_tiers(
            {'沈知韫': {'体力': 70}}, {}, {}, ['沈知韫'],
            just_expired_buffs=[{'target': '沈知韫', 'name': '身理背叛', 'domain': 'sensual', 'tier': 'L3', 'modifier': 'aphrodisiac_potent'}],
        )
        self.assertEqual(vt_wd['沈知韫']['tier'], 'withdrawal_crash')

    # ------------------------------------------------------------------
    # P2-1 / P2-2 / P2-3: SHOP-022/023/043/044, dual-track synergy, fusion inheritance, director buff gates
    # ------------------------------------------------------------------
    def test_11_p2_erotic_mechanics_fusion_and_director_buff_gates(self):
        # 1) SHOP-022 aphrodisiac_potent & SHOP-023 sensory_lock & wardrobe dual-track synergy
        st = save_store.default_state()
        st['location'] = '徐家主宅'
        st['panels']['沈知韫'].update({'羞耻': 70, '欲望': 65, '高潮': 10, '体力': 80})
        st['intimate']['present_actors'] = ['沈知韫']
        st['intimate']['privacy'] = 'locked_private'
        st['intimate']['scene_active'] = True
        st['buffs']['actors']['沈知韫'] = [{
            'name': '身理背叛', 'effect_id': 'sensory', 'domain': 'sensual', 'tier': 'L3',
            'turns': 3, 'modifier': 'aphrodisiac_potent', 'effect': '躯体背叛',
        }]
        # Equip wardrobe aura item for dual-track synergy
        st['intimate']['wardrobe']['沈知韫']['owned'] = [{
            'id': 'W-99', 'name': '暗绯真丝吊带', 'system_effect': 'aura:绯丝余香:L1:贴身暗香',
            'wardrobe': {'slot': 'outer', 'occupies': ['outer'], 'layer': 2, 'boldness': 3, 'linked_zone': 'chest', 'traits': ['sheer']},
        }]
        st['intimate']['wardrobe']['沈知韫']['equipped'] = {'outer': 'W-99'}
        notes = []
        ic.advance_intimate_state(
            st, {'shame_events': {'沈知韫': ['C烈度_轻度']}, 'ds_events': {}, 'affection_events': {}},
            category='C', active_cast=['沈知韫'], location='徐家主宅',
            facts=[{'kind': 'touch', 'heroine': '沈知韫', 'initiator': '徐志北', 'target': '沈知韫', 'occurred': True, 'eligible': True, 'result': 'confirmed', 'zone': 'chest', 'region': '胸口', 'rank': 2, 'order': 1, 'evidence': '指尖轻抚她胸口'}],
            scene_state={'intimate_active': True, 'privacy': 'locked_private', 'present_actors': ['沈知韫']},
            calc_notes_out=notes,
        )
        txt_notes = ' '.join(n.get('text', '') for n in notes)
        self.assertIn('身理背叛禁露躯体反差', txt_notes)
        self.assertIn('衣橱情趣光环 × 主动官能双轨催化', txt_notes)

        # 2) Fusion modifier inheritance (allowed vs blocked global remedies)
        m_ok, w_ok = sp._resolve_inherited_fusion_modifier(
            {'catalog_id': 'SHOP-025', 'name': '双生共感秘戒'},
            'buff:改制暗震:2:L2:sensual:actor:贴身隐秘微震',
        )
        self.assertEqual(m_ok, 'remote_vibe')
        self.assertFalse(w_ok)
        m_blk, _ = sp._resolve_inherited_fusion_modifier(
            {'catalog_id': 'SHOP-039', 'name': '无形薄茧'},
            'buff:薄茧改制:2:L2:stealth:host:隐匿保护',
        )
        self.assertIsNone(m_blk)
        _, w_009 = sp._resolve_inherited_fusion_modifier(
            {'catalog_id': 'SHOP-009', 'name': '调香精油'},
            'buff:改制暖油:2:L1:sensual:actor:温润催热',
        )
        self.assertTrue(w_009)

        # 3) Catalog & World Beats counts + real requires_buff_modifier gating
        cat = sp.load_shop_catalog(ROOT, optional=False)
        self.assertEqual(len(cat['items']), 44)
        ids = {x['id']: x for x in cat['items']}
        self.assertIn('SHOP-043', ids)
        self.assertIn('SHOP-044', ids)
        self.assertIsNotNone(sp.VALID_SYSTEM_EFFECT_RE.fullmatch(ids['SHOP-043']['system_effect']))
        self.assertIsNotNone(sp.VALID_SYSTEM_EFFECT_RE.fullmatch(ids['SHOP-044']['system_effect']))

        wcat = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        beats = wcat['beats']
        self.assertEqual(len(beats), 203)
        self.assertEqual(sum(1 for b in beats if b.get('category') == 'erotic_accident'), 150)
        by_id = {b['id']: b for b in beats}
        self.assertEqual(by_id['BEAT-T3-EROTIC-SHEN-REMOTE-RING'].get('requires_buff_modifier'), ['remote_vibe'])
        self.assertEqual(by_id['BEAT-T3-EROTIC-WEI-RIBBON-RESTRAINT'].get('requires_buff_modifier'), ['restraint'])
        for new_bid in (
            'BEAT-T2-EROTIC-SILENCE-FADE-RISK',
            'BEAT-T2-EROTIC-BLINDSPOT-TABLE-TOUCH',
            'BEAT-T3-EROTIC-FLUID-DINNER-SCARE',
            'BEAT-T3-EROTIC-APHRO-WITHDRAWAL-SNAP',
        ):
            self.assertIn(new_bid, by_id)

        # Verify roll_director_beat NEVER picks REMOTE-RING without active remote_vibe buff
        st_dir = save_store.default_state()
        st_dir['location'] = '公司'
        st_dir['cast'] = ['沈知韫']
        st_dir['presence']['沈知韫'] = {'location': '公司', 'reason': '办公'}
        st_dir['presence']['徐志北'] = {'location': '公司', 'reason': '办公'}
        st_dir['panels']['系统宿主']['商业嗅觉'] = 30
        st_dir['panels']['沈知韫'].update({'好感': 75, '羞耻': 60, '堕落': 35, '欲望': 45})
        st_dir['intimate']['present_actors'] = ['沈知韫']
        rt_dir = {'clock': {'day': 3, 'time': '15:00'}, 'action_index': 5}
        for seed_i in range(25):
            st_dir['director']['sensual_drought'] = 5
            st_dir['director']['heroine_cd'] = 0
            st_dir['director']['event_cooldowns'] = {}
            roll = sp.roll_director_beat(
                ROOT, st_dir, '', rt_dir, '周三',
                rng=__import__('random').Random(seed_i + 100),
            )
            if isinstance(roll, dict):
                self.assertNotEqual(roll.get('event_id'), 'BEAT-T3-EROTIC-SHEN-REMOTE-RING')

    # ------------------------------------------------------------------
    # P1-4: Frontend JS contracts (no engineering leaks, no false覆盖, new stage/console cues)
    # ------------------------------------------------------------------
    def test_12_frontend_buff_ux_contracts(self):
        js = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        self.assertNotIn("b.source_item_id && `来源 ${b.source_item_id}`", js)
        self.assertIn('function cleanBuffEffectText(', js)
        self.assertIn('concierge:clear_room', js)
        self.assertIn('temper:focus_wager', js)
        self.assertIn('temper:imprint:', js)
        self.assertIn('DISTINCT_BUFF_MODIFIERS', js)
        self.assertIn('ic-zone-badge is-imprint', js)
        self.assertIn('ic-zone-badge is-fabric', js)
        self.assertIn('rephrase:${who}:', js)

        css = (ROOT / 'story_client.css').read_text(encoding='utf-8')
        self.assertLess(len(css.splitlines()), 7500)
        self.assertIn('.ic-zone-btn.is-imprinted', css)
        self.assertIn('.ic-zone-badge.is-imprint', css)
        self.assertIn('nonWardrobePassiveLevel', js)
        self.assertIn('addedRephraseFor', js)

    # ------------------------------------------------------------------
    # Adversarial Hardening Regressions (P0/P1 boundaries)
    # ------------------------------------------------------------------
    def test_13_adversarial_p0_new_beats_reachable_and_anti_bypass(self):
        # 1) All 4 new required_cast:[] beats MUST be reachable when their buff gate is active,
        #    and MUST NOT fire when host is alone or under fluid_relief_grace!
        wcat = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        by_id = {b['id']: b for b in wcat['beats']}
        cases = [
            ('BEAT-T2-EROTIC-SILENCE-FADE-RISK', '徐家主宅', 'semi_open', '15:00',
             lambda s: s['buffs']['zones'].append({'name': '静默帷幕', 'effect_id': 'silence', 'domain': 'stealth', 'tier': 'L1', 'turns': 2, 'location': '徐家主宅'})),
            ('BEAT-T2-EROTIC-BLINDSPOT-TABLE-TOUCH', '徐家主宅', 'open_public', '19:30',
             lambda s: s['buffs']['host'].append({'name': '视觉盲区', 'effect_id': 'blindspot', 'domain': 'stealth', 'tier': 'L1', 'turns': 2})),
            ('BEAT-T3-EROTIC-FLUID-DINNER-SCARE', '徐家主宅', 'open_public', '19:30',
             lambda s: s['buffs']['actors']['沈知韫'].append({'name': '持续_体液锁定', 'effect_id': 'fluid_lock', 'domain': 'physiology', 'tier': 'L3', 'turns': 18, 'decay_mode': 'global_turn'})),
            ('BEAT-T3-EROTIC-APHRO-WITHDRAWAL-SNAP', '徐家主宅', 'semi_open', '21:00',
             lambda s: s['buffs']['actors']['沈知韫'].append({'name': '身理背叛', 'effect_id': 'sensory', 'domain': 'sensual', 'tier': 'L3', 'turns': 2, 'modifier': 'aphrodisiac_potent'})),
        ]
        for bid, loc, priv, tstr, setup_fn in cases:
            st_b = save_store.default_state()
            st_b['location'] = loc
            st_b['cast'] = ['沈知韫']
            st_b['presence']['徐志北'] = {'location': loc, 'reason': '居家'}
            st_b['presence']['沈知韫'] = {'location': loc, 'reason': '居家'}
            st_b['intimate']['present_actors'] = ['沈知韫']
            st_b['intimate']['privacy'] = priv
            st_b['panels']['系统宿主']['商业嗅觉'] = 40
            st_b['panels']['沈知韫'].update({'好感': 75, '羞耻': 55, '堕落': 40, '欲望': 60})
            st_b['director']['sensual_drought'] = 6
            setup_fn(st_b)
            # Restrict catalog to just this beat (and disable emergent spark) so deterministic roll proves reachability
            only_cat = {**wcat, 'beats': [by_id[bid]], 'sensual_spark_matrix': {}}
            with mock.patch.object(sp, 'load_world_beats', return_value=only_cat):
                roll = sp.roll_director_beat(
                    ROOT, st_b, '', {'clock': {'day': 4, 'time': tstr}, 'action_index': 6}, '周四',
                    rng=__import__('random').Random(42),
                )
            self.assertIsInstance(roll, dict, f'{bid} was unreachable!')
            self.assertEqual(roll.get('event_id'), bid)

        # 1b) Solo host with silence MUST NOT trigger heroine beat BEAT-T2-EROTIC-SILENCE-FADE-RISK
        st_solo = save_store.default_state()
        st_solo['location'] = '徐家主宅'
        st_solo['cast'] = []
        st_solo['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '独处'}
        st_solo['intimate']['present_actors'] = []
        st_solo['intimate']['privacy'] = 'semi_open'
        st_solo['director']['sensual_drought'] = 6
        st_solo['buffs']['zones'].append({'name': '静默帷幕', 'effect_id': 'silence', 'domain': 'stealth', 'tier': 'L1', 'turns': 2, 'location': '徐家主宅'})
        with mock.patch.object(sp, 'load_world_beats', return_value={**wcat, 'beats': [by_id['BEAT-T2-EROTIC-SILENCE-FADE-RISK']], 'sensual_spark_matrix': {}}):
            roll_solo = sp.roll_director_beat(ROOT, st_solo, '', {'clock': {'day': 4, 'time': '15:00'}, 'action_index': 6}, '周四', rng=__import__('random').Random(1))
        self.assertNotEqual((roll_solo or {}).get('event_id'), 'BEAT-T2-EROTIC-SILENCE-FADE-RISK')

        # 1c) fluid_relief_grace blocks BEAT-T3-EROTIC-FLUID-DINNER-SCARE
        st_grace = save_store.default_state()
        st_grace['location'] = '徐家主宅'
        st_grace['cast'] = ['沈知韫']
        st_grace['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '居家'}
        st_grace['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '居家'}
        st_grace['intimate']['present_actors'] = ['沈知韫']
        st_grace['intimate']['privacy'] = 'open_public'
        st_grace['intimate']['afterglow_window']['沈知韫'] = {'turns': 2, 'fluid_relief_grace': True}
        st_grace['panels']['沈知韫'].update({'好感': 75, '羞耻': 55, '堕落': 40, '欲望': 60})
        st_grace['director']['sensual_drought'] = 6
        st_grace['buffs']['actors']['沈知韫'].append({'name': '持续_体液锁定', 'effect_id': 'fluid_lock', 'domain': 'physiology', 'tier': 'L3', 'turns': 18, 'decay_mode': 'global_turn'})
        with mock.patch.object(sp, 'load_world_beats', return_value={**wcat, 'beats': [by_id['BEAT-T3-EROTIC-FLUID-DINNER-SCARE']], 'sensual_spark_matrix': {}}):
            roll_g = sp.roll_director_beat(ROOT, st_grace, '', {'clock': {'day': 4, 'time': '19:30'}, 'action_index': 6}, '周四', rng=__import__('random').Random(1))
        self.assertNotEqual((roll_g or {}).get('event_id'), 'BEAT-T3-EROTIC-FLUID-DINNER-SCARE')

        # 2) Custom Shop Forge anti-bypass: T1 reusable_tool + mist_rewind MUST be lifted to T4 consumable_target
        st_cs = save_store.default_state()
        st_cs['panels']['系统宿主'].update({'积分': 500, '商业嗅觉': 80, '魅力': 80})
        smuggle_raw = json.dumps({'custom_items': [{
            'name': '平价回溯香丸', 'shelf': 'abyss', 'grade': 'T1', 'category': 'daily',
            'usage_mode': 'reusable_tool', 'price': 10, 'pack_qty': 1,
            'desc': '一枚看似平平无奇的暖木香丸，实则暗藏回溯口风的诡奇效用，可在失言后圆场挽回局势。',
            'system_effect': 'buff:轻语缓意:2:L1:mental:actor:柔声缓和气氛并重塑口风印象',
            'buff_modifier': 'mist_rewind',
            'tactical_tip': '用于失言后圆场',
        }]}, ensure_ascii=False)
        um_cs = {'host_biz': 80, 'heroine_affs': {'沈知韫': 80, '苏婉青': 80, '徐念薇': 80}, 'max_depravity': 80, 'host_charm': 80}
        forged_res = sp._validate_custom_shop_forge_output(
            smuggle_raw, max_grade='T4', preferred_shelf='abyss', all_catalog_by_id={},
            existing_names_set=set(), um=um_cs, charm_disc=0.0,
        )
        forged_items = forged_res['items']
        self.assertEqual(forged_items[0]['grade'], 'T4')
        self.assertEqual(forged_items[0]['usage_mode'], 'consumable_target')

        # 3) 2-Step Fusion anti-bypass: gift carrying buff_modifier='mist_rewind' + reusable_tool MUST stay consumable_target
        base_g = {
            'id': 'ITEM-9', 'name': '改制香囊', 'grade': 'T4', 'category': 'daily',
            'usage_mode': 'gift', 'giftable': True, 'catalog_id': '',
            'buff_modifier': 'mist_rewind',
            'system_effect': 'buff:暗香回溯:2:L2:mental:actor:淡化失言疑痕与近期芥蒂',
        }
        mat_r = {
            'id': 'ITEM-10', 'name': '精致银坠', 'grade': 'T1', 'category': 'daily',
            'usage_mode': 'reusable_tool', 'giftable': False, 'catalog_id': '',
            'system_effect': '',
        }
        fuse_raw = json.dumps({
            'name': '回溯银香坠', 'desc': '将暗藏回溯香意的锦囊改制成精巧银坠，可随身携带并在必要时引出淡香替失言圆场。',
            'system_effect': 'buff:暗香回溯:2:L2:mental:actor:淡化失言疑痕与近期芥蒂',
            'usage_mode': 'reusable_tool', 'giftable': False, 'category': 'daily', 'grade': 'T4', 'remark': '融合试炼',
        }, ensure_ascii=False)
        fused_spec = sp._validate_ai_fusion_result(
            fuse_raw, base_it=base_g, mat_it=mat_r, base_is_dev=False,
            base_eff=base_g['system_effect'], min_rank=1, max_rank=4, raw_custom='',
        )
        self.assertEqual(fused_spec['usage_mode'], 'consumable_target')

    def test_14_adversarial_p1_overnight_voice_sanitizer_wager_micro_rephrase_freetext(self):
        # 1) Overnight expiry MUST NOT trigger withdrawal_crash in voice_director OR dramatic crash in Zone 2
        vt_ov = vd.build_heroine_item_voice_tiers(
            {'沈知韫': {'体力': 80}}, {}, {}, ['沈知韫'],
            just_expired_buffs=[{'target': '沈知韫', 'name': '身理背叛', 'domain': 'sensual', 'tier': 'L3', 'modifier': 'aphrodisiac_potent', 'reason': 'overnight'}],
        )
        self.assertNotIn('沈知韫', vt_ov)
        st_ov_z2 = save_store.default_state()
        st_ov_z2['cast'] = ['沈知韫']
        st_ov_z2['just_expired_buffs'] = [{
            'scope': 'actor', 'target': '沈知韫', 'name': '身理背叛', 'domain': 'sensual',
            'tier': 'L3', 'modifier': 'aphrodisiac_potent', 'reason': 'overnight', 'effect': '潮热',
        }]
        brief_ov = sc.compile_state_qualitative_brief(st_ov_z2, '', '', '')
        self.assertIn('昨夜残效已随整夜安眠散尽', brief_ov)
        self.assertNotIn('骤然退散后理智猛然回笼', brief_ov)

        # 2) Voice Director Track 7/10 contradiction pruning: remote_vibe_covert suppresses languor_breath at sta=25
        _vd_sys, vd_user = vd.build_voice_director_prompt(
            [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你先出去。'}],
            tier='drama', tts_model='s3-pro',
            stamina_tiers={'沈知韫': {'tier': 'languor_breath', 'cue': '腰软发糯'}},
            item_tiers={'沈知韫': {'tier': 'remote_vibe_covert', 'cue': '半公开暗震强忍'}},
        )
        self.assertIn('item_wardrobe_cues', vd_user)
        self.assertNotIn('stamina_cues', vd_user)

        # 3) Scale wager: dual-reason (vigilance_evade + bold_push) MUST surface BOTH silence AND remote_vibe auto_free chips!
        st_w2 = save_store.default_state()
        st_w2['location'] = '徐家主宅'
        st_w2['cast'] = ['沈知韫']
        st_w2['intimate']['present_actors'] = ['沈知韫']
        st_w2['intimate']['privacy'] = 'thin_wall'
        st_w2['vigilance']['目标']['沈知韫']['警惕'] = 60
        st_w2['buffs']['zones'] = [{'name': '静默帷幕', 'effect_id': 'silence', 'domain': 'stealth', 'tier': 'L1', 'turns': 2, 'location': '徐家主宅'}]
        st_w2['buffs']['actors']['沈知韫'] = [{'name': '隔空共感', 'effect_id': 'sensory', 'domain': 'sensual', 'tier': 'L2', 'turns': 2, 'modifier': 'remote_vibe'}]
        prev_w2 = sw.build_wager_preview(st_w2, action='压低声息贴近试探她的底线', selection={'option_id': 'C'})
        ids_w2 = {s['id'] for s in prev_w2['available_stakes']}
        self.assertIn('buff_zone_silence', ids_w2)
        self.assertIn('buff_remote_vibe', ids_w2)

        # 4) micro_interaction: 5+ routine cues MUST NOT truncate active remote_vibe/fluid_lock hints
        st_mi = save_store.default_state()
        st_mi['npc_mind']['沈知韫'].update({'resentment': 20, 'mood': '略显倦意', 'mood_ttl': 2, 'preoccupation': '财务会议'})
        st_mi['intimate']['tipsy_turns']['沈知韫'] = 1
        st_mi['intimate']['public_mask']['沈知韫'] = {'turns': 2}
        st_mi['intimate']['adrenaline_window']['沈知韫'] = {'turns': 2}
        st_mi['buffs']['actors']['沈知韫'] = [
            {'name': '隔空共感', 'effect_id': 'sensory', 'domain': 'sensual', 'tier': 'L2', 'turns': 2, 'modifier': 'remote_vibe'},
        ]
        hints_full = mi.build_hidden_state_hints(st_mi, ['沈知韫'], offstage_phone=False)
        self.assertIn('贴身暗震', hints_full['沈知韫'])

        # 5) Daily A/B sanitizer: pure polite A turn with active remote_vibe MUST STILL drop hallucinated DS_04/SHAME_19/AFFECTION_12!
        with tempfile.TemporaryDirectory(prefix='tmp_buff_san_strict-') as tmp:
            troot, st_s, ly_s, recent_s = _bootstrap_workspace(Path(tmp))
            st_s['buffs']['actors']['沈知韫'] = [{
                'name': '隔空共感', 'effect_id': 'sensory', 'domain': 'sensual', 'tier': 'L2',
                'turns': 2, 'modifier': 'remote_vibe', 'effect': '暗震',
            }]
            save_store.save_bundle(troot, st_s, ly_s, recent_s)
            files_s = rr.RoundStore(troot)._files()
            res_polite = {
                'category': 'A',
                'events': [
                    {'group': 'ds_events', 'target': '沈知韫', 'tags': ['刺激_物理'], 'evidence': '递过文件签字'},
                    {'group': 'shame_events', 'target': '沈知韫', 'tags': ['心理破冰_暧昧试探'], 'evidence': '点头致谢'},
                    {'group': 'affection_events', 'target': '沈知韫', 'tags': ['欲拒还迎_嘴硬心软'], 'evidence': '低头看报表'},
                ],
            }
            ir._sanitize_settlement_mechanical_noise({'resolution': res_polite}, {'action': '把季度报表递给沈知韫签字'}, files_s, troot, raw_input='把季度报表递给沈知韫签字')
            self.assertEqual(res_polite['events'], [])

        # 6) _target_item_result (host_laws) rejects heroine breathing prose & passive wearing
        hl_item = {'id': 'ITEM-010', 'name': '玄玉调息吊坠', 'usage_mode': 'reusable_tool', 'system_effect': 'host_endure:L1:随身贴肤调息，常规行动体力消耗各减一'}
        res_heroine = sp._target_item_result(ic, {'code': 'use_item', 'item_id': 'ITEM-010', 'target': '徐志北'}, hl_item, [{'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫合眼稳住气息。'}], ['沈知韫'], [])
        self.assertIsNotNone(res_heroine)
        res_passive = sp._target_item_result(ic, {'code': 'use_item', 'item_id': 'ITEM-010', 'target': '徐志北'}, hl_item, [{'kind': 'narration', 'text': '玄玉调息吊坠贴身垂在胸前。'}], ['沈知韫'], [])
        self.assertIsNotNone(res_passive)

        # 7) _advance_item_choices guards: negation, everyday 安抚, wrong multi-heroine target, coexisting SHOP-014 + SHOP-027
        st_rp = save_store.default_state()
        st_rp['buffs']['actors']['沈知韫'] = [
            {'effect_id': 'rephrase', 'name': '覆水回溯', 'domain': 'mental', 'tier': 'L2', 'turns': 2, 'modifier': 'mist_rewind', 'source_item_id': 'ITEM-27'},
            {'effect_id': 'rephrase', 'name': '真言回顾', 'domain': 'mental', 'tier': 'L2', 'turns': 2, 'source_item_id': 'ITEM-14'},
        ]
        # Everyday 安抚 with 0 resentment/vigilance MUST NOT burn SHOP-027
        sp._advance_item_choices(st_rp, ['沈知韫'], '我轻拍沈知韫的背安抚着她。', [], [])
        self.assertFalse(st_rp['buffs']['actors']['沈知韫'][0].get('spent'))
        # Negation MUST NOT burn SHOP-014
        sp._advance_item_choices(st_rp, ['沈知韫'], '先别追问沈知韫这件事。', [], [])
        self.assertFalse(st_rp['buffs']['actors']['沈知韫'][1].get('spent'))
        # Multi-heroine wrong target MUST NOT burn 沈知韫's SHOP-014
        sp._advance_item_choices(st_rp, ['沈知韫', '苏婉青'], '我瞥了沈知韫一眼，转头追问苏婉青实话。', [], [])
        self.assertFalse(st_rp['buffs']['actors']['沈知韫'][1].get('spent'))
        # Triggering truth probe spends ONLY SHOP-014 and leaves SHOP-027 unspent!
        sp._advance_item_choices(st_rp, ['沈知韫'], '我盯住沈知韫追问，让她别瞒着说实话。', [], [])
        self.assertFalse(st_rp['buffs']['actors']['沈知韫'][0].get('spent'))
        self.assertTrue(st_rp['buffs']['actors']['沈知韫'][1].get('spent'))
        self.assertTrue(st_rp['micro_states']['沈知韫']['confusion_debt'])

        # 8) _has_free_text_active_item_use negation & single-char verb false positive guards
        st_ft = save_store.default_state()
        st_ft['items']['active'] = [{
            'id': 'ITEM-001', 'name': '隐纹温感耳骨扣', 'usage_mode': 'reusable_tool', 'status': '仓库中',
            'system_effect': 'buff:微震暗挑:2:L1:sensual:actor:微温轻震',
        }, {
            'id': 'ITEM-002', 'name': '微醺冰酒', 'usage_mode': 'consumable_target', 'status': '仓库中',
            'system_effect': 'buff:微醺松防:2:L1:sensual:actor:微醺',
        }]
        self.assertFalse(sp._has_free_text_active_item_use('我手里握着隐纹温感耳骨扣，并没有给她戴上。', st_ft))
        self.assertFalse(sp._has_free_text_active_item_use('「那瓶微醺冰酒留着吧。」我贴近她耳边低声说。', st_ft))
        self.assertFalse(sp._has_free_text_active_item_use('我看着隐纹温感耳骨扣，随手递给她一杯温水。', st_ft))
        self.assertTrue(sp._has_free_text_active_item_use('我拿出隐纹温感耳骨扣，凑近给她戴上。', st_ft))

        # 9) scene_cluster build_batch_stage2_bundle clips out-of-range voice_scripts from interrupted beat
        cl_mock = {'beats': [
            {'id': 'b1', 'player_input': 'p1', 'messages': [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '一'}],
             'voice_scripts': {'tier': 'free', 'tts_model': 's3-pro-free', 'scripts': [{'idx': 0, 'voice_script': '[low] 一'}, {'idx': 1, 'voice_script': '[bad] 溢出'}]}},
            {'id': 'b2', 'player_input': 'p2', 'messages': [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '二'}]},
        ]}
        bundle_cl = scluster.build_batch_stage2_bundle(cl_mock)
        vs_map = {s['idx']: s['voice_script'] for s in bundle_cl['checkpoint']['voice_scripts']['scripts']}
        self.assertIn(0, vs_map)
        self.assertNotIn(1, vs_map)


if __name__ == '__main__':
    unittest.main()
