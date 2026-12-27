#!/usr/bin/env python3
"""Adversarial hardening regression tests for Phase-1 9-attribute overhauls.

Covers real ir.view() / effective_state integration shapes, chaotic free-play inputs,
mid-playback interrupt wager_verdicts preservation, early-morning REST>=6h overnight parity,
compiler charm/biz pass-through + Shen Q4 dedup, and strict +0 static prefix invariants.
"""
import base64
import copy
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic_mod
import interaction_runtime as ir
import round_runtime as rr
import save_store
import story_compiler as sc
import story_progression as sp
import voice_director as vd


def _make_isolated_root(tmp_dir: Path) -> Path:
    """Create a lightweight isolated project copy (symlink read-only assets, copy writable save files)."""
    iso = tmp_dir / 'proj'
    iso.mkdir(parents=True, exist_ok=True)
    for py_f in ROOT.glob('*.py'):
        shutil.copy2(py_f, iso / py_f.name)
    for name in ('txt文件', '知识库', 'story_config.json'):
        src = ROOT / name
        if src.exists():
            dst = iso / name
            if src.is_dir():
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
    import importlib.util as _ilu
    _sp_op = _ilu.spec_from_file_location('_p1_adv_opening', iso / '存档开局随机盲盒.py')
    _op_mod = _ilu.module_from_spec(_sp_op)
    _sp_op.loader.exec_module(_op_mod)
    _op_mod.initialize_prologue(iso, 'init-p1-adv', scenario_id='zhiyun_sunday_noon')
    return iso


def test_voice_director_all_8_tracks_on_real_ir_view():
    """Defect #1: All 8 voice director tracks must work on REAL ir.view() list[str] panels AND raw dict panels."""
    with tempfile.TemporaryDirectory() as td:
        iso = _make_isolated_root(Path(td))
        st, ly, _ = save_store.load_bundle(iso)
        st['mechanics']['depravity_unlocked_caps'] = {'沈知韫': 100, '苏婉青': 100, '徐念薇': 100}
        st['panels']['沈知韫'].update({
            '好感': 80, '欲望': 88, '堕落': 72, '羞耻': 82, '体力': 80, '高潮': 86, '被动': 4,
        })
        st['panels']['苏婉青'].update({
            '好感': 70, '欲望': 50, '堕落': 92, '羞耻': 35, '体力': 25, '高潮': 90, '被动': 4,
        })
        st['intimate']['scene_active'] = True
        st['intimate']['privacy'] = 'locked_private'
        st['intimate']['acute_shame'] = {'沈知韫': 55, '苏婉青': 60}
        st['intimate']['control'] = {'沈知韫': 45, '苏婉青': -55}
        st['intimate']['body_dev']['沈知韫']['chest'] = 85
        st['intimate']['host_phys']['vigor'] = 75
        st['mechanics'].setdefault('physiology_history', {})['沈知韫'] = [
            {'day': 2, 'round': 1, 'seq': 0, 'kind': 'observe', 'viewer': '徐志北'},
        ]
        save_store.save_bundle(iso, st, ly)

        store = rr.RoundStore(iso)
        files = store._files()
        v = ir.view(store, files)
        assert isinstance(v.get('panels'), list), 'ir.view() panels must be list[str]'

        cast = ['沈知韫', '苏婉青']
        des_v = vd.build_heroine_desire_voice_tiers(v['panels'], cast)
        dep_v = vd.build_heroine_depravity_voice_tiers(v['panels'], cast, privacy='locked_private', intimate_active=True)
        sha_v = vd.build_heroine_shame_voice_tiers(v['panels'], cast, acute_shame_map=v['intimate']['acute_shame'], intimate_active=True)
        org_v = vd.build_heroine_orgasm_voice_tiers(v['panels'], v['intimate'], cast, intimate_active=True)
        crm_v = vd.build_heroine_creampie_voice_tiers(v['panels'], v['buffs'], v['physiology'], cast, privacy='locked_private')
        bd_v = vd.build_heroine_body_dev_voice_tiers(v['panels'], v['intimate'], cast, intimate_active=True, privacy='locked_private')
        sta_v = vd.build_heroine_stamina_voice_tiers(v['panels'], v['intimate'], cast, intimate_active=True)
        ctl_v = vd.build_heroine_control_voice_tiers(v['panels'], v['intimate'], cast, intimate_active=True, privacy='locked_private')

        assert des_v.get('沈知韫', {}).get('tier') == 'high', f'desire broken on ir.view(): {des_v}'
        assert dep_v.get('沈知韫', {}).get('tier') == 'deep', f'depravity broken on ir.view(): {dep_v}'
        assert sha_v.get('沈知韫', {}).get('tier') == 'acute_contrast', f'shame broken on ir.view(): {sha_v}'
        assert org_v.get('沈知韫', {}).get('tier') == 'edge', f'orgasm broken on ir.view(): {org_v}'
        assert crm_v.get('沈知韫', {}).get('tier') == 'scare', f'creampie broken on ir.view(): {crm_v}'
        assert bd_v.get('沈知韫', {}).get('tier') == 'body_trigger', f'body_dev broken on ir.view(): {bd_v}'
        assert ctl_v.get('沈知韫', {}).get('tier') == 'dominated_yield', f'control broken on ir.view(): {ctl_v}'
        # Stamina <= 35 guardrail: 苏婉青 (体力=25) must stay silent on all non-fatigue tracks, and trigger stamina fatigue!
        assert '苏婉青' not in des_v and '苏婉青' not in dep_v and '苏婉青' not in sha_v and '苏婉青' not in org_v
        assert sta_v.get('苏婉青', {}).get('tier') in ('fatigue', 'exhausted', 'languor_breath'), f'stamina fatigue expected: {sta_v}'

        # Parity check between list[str] (ir.view) and dict (bundle_state)
        assert des_v == vd.build_heroine_desire_voice_tiers(st['panels'], cast)
        assert dep_v == vd.build_heroine_depravity_voice_tiers(st['panels'], cast, privacy='locked_private', intimate_active=True)
        assert sha_v == vd.build_heroine_shame_voice_tiers(st['panels'], cast, acute_shame_map=st['intimate']['acute_shame'], intimate_active=True)
        assert org_v == vd.build_heroine_orgasm_voice_tiers(st['panels'], st['intimate'], cast, intimate_active=True)

        # Verify interaction_runtime.material() voice_context passes bundle_state panels/buffs
        ir_src = (ROOT / 'interaction_runtime.py').read_text(encoding='utf-8')
        assert "bundle_state.get('panels') or effective_state.get('panels')" in ir_src
        assert "bundle_state.get('buffs') or effective_state.get('buffs')" in ir_src
    print('[PASS] test_voice_director_all_8_tracks_on_real_ir_view')


def test_cocoon_buff_visible_on_real_ir_view_and_stage1_zone2():
    """Defect #2: has_active_cocoon_buff & Stage 1 Zone 2 【无形薄茧·深渊种印】 must fire on real ir.view()."""
    with tempfile.TemporaryDirectory() as td:
        iso = _make_isolated_root(Path(td))
        st, ly, _ = save_store.load_bundle(iso)
        st['intimate']['scene_active'] = True
        st['intimate']['privacy'] = 'locked_private'
        st['buffs'] = save_store.normalize_buffs_state(st.get('buffs'))
        st['buffs']['host'].append({
            'name': '无形薄茧',
            'effect_id': 'invisible_cocoon',
            'modifier': 'invisible_cocoon',
            'domain': 'physiology',
            'tier': 'L2',
            'turns': 4,
            'effect': '生机截留并化作深渊种印余温',
        })
        save_store.save_bundle(iso, st, ly)

        store = rr.RoundStore(iso)
        v = ir.view(store, store._files())
        assert 'host_buffs' in v and isinstance(v['host_buffs'], list)
        assert ic_mod.has_active_cocoon_buff(v) is True, 'has_active_cocoon_buff failed on ir.view() host_buffs'

        brief = sc.compile_state_qualitative_brief(v, '', text='紧贴着她深入')
        assert '【无形薄茧·深渊种印】' in brief, f'Zone 2 missed cocoon cue on ir.view(): {brief}'

        # Actor-level fallback on flattened ir.view() buffs dict + expired turns=0 guard
        v_actor = {'buffs': {'沈知韫': [{'name': '无形薄茧', 'modifier': 'invisible_cocoon', 'turns': 2}]}}
        assert ic_mod.has_active_cocoon_buff(v_actor, heroine='沈知韫') is True
        v_expired = {'host_buffs': [{'name': '无形薄茧', 'modifier': 'invisible_cocoon', 'turns': 0}]}
        assert ic_mod.has_active_cocoon_buff(v_expired) is False
    print('[PASS] test_cocoon_buff_visible_on_real_ir_view_and_stage1_zone2')


def test_freeplay_chaotic_input_regex_guards():
    """Defect #3: Negated, sarcastic, angry, and everyday errand inputs must not false-trigger events or hand_over."""
    engine = rr._engine(ROOT, ROOT)
    # 1. HOST_09 / HOST_10 / HOST_11
    biz_neg_quotes = [
        '沈知韫在集团楼下等车，没有提任何公事',
        '沈董事长喝了口温水，低头翻着画册',
        '集团走廊里擦肩而过，只聊了几句晚饭',
        '两人闲聊着完全没谈商业的事，压根没碰公司账目',
        '他笑说自己对股权并购一窍不通，并未提及任何条款',
    ]
    for q in biz_neg_quotes:
        admitted = sp._admit_tags(
            engine,
            [engine._event_tag('HOST_09'), engine._event_tag('HOST_10'), engine._event_tag('HOST_11')],
            '系统宿主', q, [], 'A', False,
        )
        assert not admitted, f'HOST_BIZ false positive on: {q!r} -> {admitted}'

    # Legitimate HOST_11 and downgrade to HOST_09
    g_out = {}
    adm_hi = sp._admit_tags(
        engine, [engine._event_tag('HOST_11')], '系统宿主',
        '他亮出集团并购协议的暗线漏洞，当场逼退董事会质疑', [], 'A', False, grade_out=g_out,
    )
    assert adm_hi == [engine._event_tag('HOST_11')], f'Legitimate HOST_11 rejected: {adm_hi}'

    g_down = {}
    adm_lo = sp._admit_tags(
        engine, [engine._event_tag('HOST_11')], '系统宿主',
        '他细细核对了分部报表和报价单据', [], 'A', False, grade_out=g_down,
    )
    assert adm_lo == [engine._event_tag('HOST_09')], f'Non-strategic HOST_11 should downgrade to HOST_09: {adm_lo}'

    # 2. HOST_16
    charm_neg_quotes = [
        '沈知韫被他气得呼吸一滞，冷声呵斥他站远点',
        '徐念薇一眼看穿他的心思，冷着脸走回画室',
        '他装作从容却被她当场拆穿，拂袖而去',
    ]
    for q in charm_neg_quotes:
        admitted = sp._admit_tags(engine, [engine._event_tag('HOST_16')], '系统宿主', q, [], 'A', False)
        assert not admitted, f'HOST_16 false positive on: {q!r} -> {admitted}'

    adm_charm = sp._admit_tags(
        engine, [engine._event_tag('HOST_16')], '系统宿主',
        '徐志北从容不迫，低沉声线稳住全场，沈知韫耳根泛红移开视线', [], 'A', False,
    )
    assert adm_charm == [engine._event_tag('HOST_16')], f'Legitimate HOST_16 rejected: {adm_charm}'

    # 3. DS_08 negation guard
    assert not sp._admit_tags(
        engine, [engine._event_tag('DS_08')], '沈知韫',
        '她神色如常，完全没有紧张，也并不焦虑', [], 'A', False,
    ), 'DS_08 false positive on negated tension'
    assert sp._admit_tags(
        engine, [engine._event_tag('DS_08')], '沈知韫',
        '她指节泛白，神色骤然紧绷起来', [], 'A', False,
    ) == [engine._event_tag('DS_08')]

    # 4. SHAME_19 everyday heat & angry push guards
    shame19_negs = [
        '她刚从空调房走出来，热得脸颊泛红，神色如常地递过文件',
        '她脸色一沉反手推开他，气得耳尖泛红冷喝一声',
    ]
    for q in shame19_negs:
        assert not sp._admit_tags(engine, [engine._event_tag('SHAME_19')], '沈知韫', q, [], 'A', False), (
            f'SHAME_19 false positive on: {q!r}'
        )
    assert sp._admit_tags(
        engine, [engine._event_tag('SHAME_19')], '沈知韫',
        '他贴近耳畔压低声音调笑，她耳尖泛红咬紧下唇', [], 'A', False,
    ) == [engine._event_tag('SHAME_19')]

    # 5. hand_over (_passive_facts)
    def _run_ho(msgs):
        st = save_store.default_state()
        st = copy.deepcopy(st)
        st['panels']['沈知韫'].update({'好感': 75, '堕落': 30, '羞耻': 40, '体力': 90, '被动': 3})
        st['intimate']['privacy'] = 'locked_private'
        st['intimate']['scene_active'] = True
        facts_ho = []
        grouped_ho = {g: {} for g in ('affection_events', 'shame_events', 'ds_events', 'depravity_events')}
        body_ho = {'messages': msgs, 'input': '试探'}
        sp._passive_facts(
            engine, st, body_ho, ['沈知韫'], facts_ho, grouped_ho, 'locked_private',
            None, {'day': 1, 'time': '21:00'},
        )
        return [r for r in facts_ho if r.get('kind') == 'hand_over']

    ho_neg_msgs = [
        [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '明天的晚宴菜单由你来安排吧。'}],
        [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '我可没答应把主导权交给你。'}],
        [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '谁说要把今晚的节奏交给你了？'}],
        [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '这趟司机和行程安排你来拿主意。'}],
        [{'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫冷着脸抽回手，没有把主导权交给徐志北。'}],
    ]
    for msgs in ho_neg_msgs:
        pf = _run_ho(msgs)
        assert not pf, f'hand_over false positive on {msgs}: {pf}'

    ho_pos_msgs = [
        [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '今晚的节奏都由你来带。'}],
        [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '把主动权交给你了，别让我失望。'}],
        [{'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫垂眸轻叹，顺从地把今晚的主导权交给了徐志北。'}],
    ]
    for msgs in ho_pos_msgs:
        pf = _run_ho(msgs)
        assert pf, f'Legitimate hand_over missed on {msgs}: {pf}'

    # Dead duplicate AFFECTION_12 branch removed
    sp_src = (ROOT / 'story_progression.py').read_text(encoding='utf-8')
    assert sp_src.count("tag == engine._event_tag('AFFECTION_12')") == 1, 'Duplicate dead AFFECTION_12 branch still present'
    print('[PASS] test_freeplay_chaotic_input_regex_guards')


def test_interrupt_preserves_plural_wager_verdicts():
    """Defect #4: Both story_service.py interrupt paths and sp.create must preserve plural wager_verdicts."""
    svc_src = (ROOT / 'story_service.py').read_text(encoding='utf-8')
    assert svc_src.count('orig_wager_verdicts') >= 4, 'Both interrupt paths must preserve orig_wager_verdicts'

    # Functional end-to-end check on REAL StoryService + sp.create with cluster_seal_meta={'wager_verdicts': [...]}
    import story_service as ss
    with tempfile.TemporaryDirectory() as td:
        iso = _make_isolated_root(Path(td))
        svc = ss.StoryService(iso)
        verdicts_in = [
            {'target': '沈知韫', 'outcome': 'success', 'tier': 'win', 'score': 78},
            {'target': '苏婉青', 'outcome': 'partial', 'tier': 'draw', 'score': 52},
        ]
        files = svc.store._files()
        rev = rr._revision(files)
        epoch = svc._save_epoch()
        prev_seg = ir.segment(iso, files)
        prev_seg_id = str(prev_seg['id']) if prev_seg else ''
        cp_job = {
            'request_id': 'cut-test-wager-01',
            'save_epoch': epoch,
            'base_revision': rev,
            'cluster_seal': True,
            'cluster_beat_count': 2,
        }
        cp_ctx = {
            'location': '',
            'cast': [],
            'command': None,
            'cluster_seal': True,
            'cluster_beat_count': 2,
        }
        ts_ms = 1770000000000
        outcome_cp = {
            'type': 'committed',
            'status': 'completed',
            'userMessageTimestamp': ts_ms - 10,
            'assistant': {'messageTimestamp': ts_ms},
        }
        import scene_cluster as scluster
        fg_msgs_cp = [{'kind': 'narration', 'speaker': '', 'text': '书房内的空气一时凝滞，双方各自按着筹码没有先开口。'}]
        dec_cp = {
            'prompt': '接下来怎么做？',
            'options': [
                {'id': 'A', 'text': '稳住场面继续试探。'},
                {'id': 'B', 'text': '收起话头暂时离开。'},
                {'id': 'C', 'text': '进一步施压逼问。'},
            ],
        }
        fg_script_cp = scluster.rebuild_foreground_script(fg_msgs_cp, dec_cp)
        cp_payload = {
            'foreground_text': fg_script_cp,
            'foreground_messages': fg_msgs_cp,
            'generation_ms': 10,
            'base_audit': {
                'api': 'agy_local_worker',
                'outcome': outcome_cp,
                'snapshot_message_timestamp': ts_ms,
                'tools': [],
                'read_passes': [{
                    'outcome': copy.deepcopy(outcome_cp),
                    'snapshot_message_timestamp': ts_ms,
                    'tool_start': 0,
                    'tool_count': 0,
                }],
            },
            'cluster_batch': {'beat_count': 2, 'interrupted_cut': 1},
        }
        assert ir.save_stage1_checkpoint(svc, 'cut-test-wager-01', cp_job, cp_ctx, cp_payload)
        res = sp.create(
            svc,
            {
                'request_id': 'cut-test-wager-01',
                'base_revision': rev,
                'save_epoch': epoch,
                'action': '继续对峙',
                'entry_mode': ir.MODE,
                'selection': {'segment_id': prev_seg_id, 'option_id': 'CUSTOM'} if prev_seg_id else {'segment_id': '', 'option_id': 'BEGIN'},
            },
            resume_stage2=True,
            bypass_cluster=True,
            cluster_seal_meta={
                'interrupted_by_player': True,
                'cluster_seal': True,
                'cluster_beat_count': 2,
                'wager_verdicts': verdicts_in,
            },
        )
        st_svc = svc._read()
        job_saved = st_svc['jobs']['cut-test-wager-01']
        assert job_saved.get('wager_verdicts') == verdicts_in, f'wager_verdicts lost in sp.create: {job_saved}'
        assert res['task']['request_id'] == 'cut-test-wager-01'
    print('[PASS] test_interrupt_preserves_plural_wager_verdicts')


def _run_rest_apply_staged(iso: Path, start_time: str, rest_hours: int):
    """Run real sp.apply_staged for a REST action starting at start_time for rest_hours."""
    st, ly, _ = save_store.load_bundle(iso)
    st['runtime']['clock'] = {'day': 2, 'time': start_time}
    st['panels']['系统宿主']['体力'] = 40
    st['panels']['沈知韫']['高潮'] = 75
    st['panels']['沈知韫']['体力'] = 60
    st['buffs'] = save_store.normalize_buffs_state(st.get('buffs'))
    st['buffs']['actors'].setdefault('沈知韫', []).append({
        'name': '体液留驻',
        'effect_id': 'fluid_lock',
        'domain': 'physiology',
        'tier': 'L2',
        'turns': 18,
        'effect': '温热留驻',
    })
    save_store.save_bundle(iso, st, ly)

    store = rr.RoundStore(iso)
    files = store._files()
    stage = iso / '.stage-test'
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True, exist_ok=True)
    for rel, raw in files.items():
        p = stage / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(raw)

    start_h, start_m = [int(x) for x in start_time.split(':')]
    total_m = start_h * 60 + start_m + rest_hours * 60
    end_day = 2 + (total_m // 1440)
    end_h = (total_m % 1440) // 60
    end_min = total_m % 60
    end_time = f'{end_h:02d}:{end_min:02d}'

    before_mem_b64 = base64.b64encode(files[rr.FILES[0]]).decode('ascii')
    runtime_before = copy.deepcopy(st['runtime'])
    runtime_before['clock'] = {'day': 2, 'time': start_time}

    body = {
        'request_id': f'test-rest-{start_h:02d}-{rest_hours}h',
        'selection': {'option_id': 'REST', 'rest_hours': rest_hours, 'rest_place': 'home'},
        'operation': None,
        'messages': [{'kind': 'narration', 'speaker': '', 'text': f'徐志北回房安稳歇了{rest_hours}小时。'}],
        'audit': {'reservation': {'before_memory': before_mem_b64}},
        'resolution': {
            'events': [],
            'items': [],
            'task': '',
            'memory': {'fact': '', 'importance': 'low'},
            'sleep': {'kind': 'none', 'start': '', 'end': ''},
            'conditions': {'effective_progress': False, 'npc': ''},
        },
    }
    parsed = {
        'runtime': runtime_before,
        'conditions': {'effective_progress': False, 'npc': ''},
        'cost': {'kind': 'rest', 'total': 0, 'before': 40, 'vigor_before': 100, 'intimate_discount': 0, 'endure_level': 0},
        'refund': 0,
        'net': 0,
        'events': {
            'affection_events': {}, 'desire_events': {}, 'depravity_events': {},
            'shame_events': {}, 'ds_events': {}, 'vigilance_events': {}, 'host_events': [],
        },
        'active_cast': [],
        'present': [],
        'facts': [],
        'uses': [],
        'clock': {'day': end_day, 'time': end_time},
        'elapsed': rest_hours * 60,
        'sleep': {'kind': 'none', 'start': '', 'end': ''},
        'interruption': False,
        'scene_state': None,
        'gift_outcomes': [],
    }
    engine = rr._engine(iso, stage)
    sp.apply_staged(store, engine, stage, body, files, parsed)
    st_after, _, _ = save_store.load_bundle(stage)
    return st_after


def test_rest_early_morning_overnight_parity_and_compiler_polish():
    """Defect #5: REST 01:00+6h->07:00 triggers overnight reset; 14:00+6h->20:00 does NOT; compiler passes charm/biz & deduplicates Shen Q4."""
    with tempfile.TemporaryDirectory() as td:
        iso_am = _make_isolated_root(Path(td) / 'am')
        st_am = _run_rest_apply_staged(iso_am, '01:00', 6)
        assert int(st_am['panels']['沈知韫']['高潮']) == 0, f'01:00+6h should clear orgasm: {st_am["panels"]["沈知韫"]}'
        fl_am = [
            b['turns'] for b in (st_am['buffs']['actors'].get('沈知韫') or [])
            if isinstance(b, dict) and b.get('effect_id') == 'fluid_lock'
        ]
        assert fl_am and fl_am[0] <= 12, f'01:00+6h should decay fluid_lock by 6: {fl_am}'

        iso_pm = _make_isolated_root(Path(td) / 'pm')
        st_pm = _run_rest_apply_staged(iso_pm, '14:00', 6)
        assert int(st_pm['panels']['沈知韫']['高潮']) == 75, f'14:00+6h afternoon nap must NOT trigger overnight orgasm clear: {st_pm["panels"]["沈知韫"]}'
        fl_pm = [
            b['turns'] for b in (st_pm['buffs']['actors'].get('沈知韫') or [])
            if isinstance(b, dict) and b.get('effect_id') == 'fluid_lock'
        ]
        assert fl_pm and fl_pm[0] == 18, f'14:00+6h afternoon nap must NOT trigger overnight fluid_lock -6: {fl_pm}'

    # Compiler Shen Q4 sensitivity dedup + relation_options charm/biz pass-through
    st_c = save_store.default_state()
    st_c = copy.deepcopy(st_c)
    st_c['cast'] = ['沈知韫']
    st_c['location'] = '老宅主卧'
    st_c['panels']['系统宿主'].update({'商业嗅觉': 85, '魅力': 92, '体力': 95})
    st_c['panels']['沈知韫'].update({'好感': 88, '堕落': 40, '羞耻': 35, '体力': 90, '欲望': 40, '被动': 'Lv.3'})
    st_c['npc_mind']['沈知韫']['resentment'] = 5
    st_c['intimate']['privacy'] = 'locked_private'
    st_c['intimate']['present_actors'] = ['沈知韫']
    brief_c = sc.compile_state_qualitative_brief(st_c, '', text='看着她')
    assert brief_c.count('极为敏锐') == 1, f'Shen Q4 duplicated sensitivity clause: {brief_c}'
    sc_src = (ROOT / 'story_compiler.py').read_text(encoding='utf-8')
    assert 'host_charm=charm, host_biz=biz,' in sc_src, 'story_compiler.py must forward host_charm & host_biz to relation_options'
    print('[PASS] test_rest_early_morning_overnight_parity_and_compiler_polish')


def test_static_prefix_strict_zero_growth():
    """Guardrail: Zone 0, Zone 1, Stage 2 static prompts must remain strictly +0."""
    st_s = save_store.default_state()
    st3_calm = {**st_s, 'cast': ['沈知韫', '苏婉青', '徐念薇'], 'location': '公司'}
    st3_vig = {**st_s, 'cast': ['沈知韫', '苏婉青', '徐念薇'], 'location': '徐家主宅'}
    z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='natural')
    z1_calm = sc.build_zone1_scene(ROOT, st3_calm, st3_calm['cast'], (), '', mode='dual_stream_v2')
    z1_vig = sc.build_zone1_scene(ROOT, st3_vig, st3_vig['cast'], (), '', mode='dual_stream_v2')
    projection = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
    s2 = sc.build_settlement_spec(
        ROOT, st3_calm, projection, text='递一杯温水', selected={'segment_id': 's1', 'option_id': 'A'},
        resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 2},
        runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'ready'},
        memory_text='', resolution_policy={'category_policy': 'fixed_option', 'required_category': 'A'},
        output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
    )['system_prompt']
    assert len(z0) <= 6383, f'Zone 0 drifted: {len(z0)} != 6383'
    assert len(z1_calm) == 4965, f'Zone 1 calm drifted: {len(z1_calm)} != 4965'
    assert len(z1_vig) == 5757, f'Zone 1 vig drifted: {len(z1_vig)} != 5757'
    assert len(s2) == 10417 <= 10464, f'Stage 2 drifted: {len(s2)} != 10417'
    print(f'[PASS] test_static_prefix_strict_zero_growth (Z0={len(z0)}, Z1={len(z1_calm)}/{len(z1_vig)}, S2={len(s2)})')


if __name__ == '__main__':
    test_voice_director_all_8_tracks_on_real_ir_view()
    test_cocoon_buff_visible_on_real_ir_view_and_stage1_zone2()
    test_freeplay_chaotic_input_regex_guards()
    test_interrupt_preserves_plural_wager_verdicts()
    test_rest_early_morning_overnight_parity_and_compiler_polish()
    test_static_prefix_strict_zero_growth()
    print('ALL PHASE-1 ADVERSARIAL HARDENING TESTS PASSED (6/6)')
