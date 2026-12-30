"""Run from a fresh Python process. Only code and static catalogs enter the disposable root."""
from pathlib import Path
from contextlib import contextmanager
from unittest.mock import patch
import json
import os
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ('save_store', 'story_progression', 'story_service', 'injection_core', 'round_runtime',
           'interaction_runtime', 'story_compiler', 'voice_director', 'relationship_query',
           'scene_cluster', 'micro_interaction', 'scale_wager',
           '存档清理器', '存档开局随机盲盒')
STATIC = ('互动运行配置.json', '事件注册表.json', '系统商城目录.json', '商业情报目录.json',
          '世界变故库.json', '隐秘守卫注册表.json', '关系称谓库.json', '关系称谓查询.jsonl',
          '女主常服衣橱池.json', '一键注入指南.txt', '场景交流规范.md')


@contextmanager
def isolated():
    if not __debug__ or any(name in sys.modules for name in SOURCES):
        raise RuntimeError('请用独立 Python 进程运行验收并保留断言')
    cwd, search = Path.cwd(), sys.path[:]
    with tempfile.TemporaryDirectory(prefix='abyss-clean-') as name:
        work = Path(name).resolve()
        if ROOT in work.parents or work in ROOT.parents or work == ROOT:
            raise RuntimeError('测试目录必须与项目分离')
        (work / 'txt文件').mkdir()
        for path in [*(Path(x + '.py') for x in SOURCES), *(Path('txt文件') / x for x in STATIC)]:
            shutil.copyfile(ROOT / path, work / path)
        os.chdir(work)
        sys.path.insert(0, str(work))
        try:
            yield work
        finally:
            os.chdir(cwd)
            sys.path[:] = search


def run(root):
    from flask import Flask, Response
    from werkzeug.test import Client
    import story_service
    import save_store as ss
    import 存档清理器 as cleaner
    import round_runtime as rr
    import interaction_runtime as ir
    import 存档开局随机盲盒 as opening
    assert all(Path(sys.modules[x].__file__).resolve().parent == root for x in SOURCES)
    app = Flask('newgame_test')
    app.testing = True
    story_service.register_story_routes(app, root)
    service = app.extensions['story_service']
    client = Client(app, Response)
    assert service.root == root == cleaner.DEFAULT_ROOT == opening.BASE_DIR

    def api(path, body=None, expected=200):
        url = '/api/story/' + path
        res = client.get(url) if body is None else client.post(url, json=body, headers={'X-Story-Client': '1'})
        assert res.status_code == expected, (url, res.status_code, res.get_data(as_text=True)[:300])
        return res.get_json()

    def read():
        return ss.load_bundle(root)[0]

    def store(st):
        _, mem, recent = ss.load_bundle(root)
        service.store._commit_files(ss.render_bundle_bytes(st, mem, recent))

    def new(sid, key, reroll=False):
        body = dict(request_id=key, confirm='new_game', save_epoch=service._save_epoch(),
                    scenario_id=sid, reroll_only=reroll)
        result = api('new-game', body)
        assert result['prologue']['scenario_id'] == sid and not result['replayed']
        assert api('new-game', body)['replayed']
        return result

    def reject(action, error):
        try:
            action()
        except error:
            return
        raise AssertionError('unexpected acceptance')

    if '--openings' in sys.argv:
        import contextlib
        import io
        scenarios = api('prologues')['scenarios']
        assert len(scenarios) == len(opening.OPENING_TASKS) == 12
        for index, item in enumerate(scenarios):
            sid = item['id']
            new(sid, f'opening-{index}')
            state = read()
            current = state['tasks']['current']
            key, who, limit = (current[k] for k in ('attr', 'target', 'value'))
            assert all(current[k] == opening.OPENING_TASKS[sid][k] for k in ('attr','target','value'))
            assert current['status'] == '进行中' and not state['tasks']['pending_items']
            assert not state['intimate']['scene_active'] and not state['mechanics']['host_skills']
            assert not any(sum(zones.values()) for zones in state['intimate']['body_dev'].values())
            start = state['panels'][who][key]
            assert start < limit
            row = ir.segment(root, service.store._files())
            total = ir.playback(root, row)['total']
            ir.update_playback(service.store, row, total, False, allow_catchup=True)
            ir.update_playback(service.store, row, total, True)
            engine = rr._engine(root, root)
            def advance(tag, number):
                events = ({'affection_events': {who: [tag]}} if key == '好感' else {'host_events': [tag]})
                with contextlib.redirect_stdout(io.StringIO()):
                    engine.apply_story_events(events, None, number, current_day=1,
                                              active_cast=state['intimate']['present_actors'], action_category='B',
                                              effective_progress=True, action_index=number - 1)
                return read()
            # Boundary probes are separate from the event-only route below.
            for offset in (-1, 0):
                probe = read()
                probe['panels'][who][key] = limit + offset
                text = ss.render_memory_txt(probe, ss.load_bundle(root)[1])
                with contextlib.redirect_stdout(io.StringIO()):
                    reward = engine.process_task_system(None, 2, engine.MEMORY_FILE, sim_content=text)
                assert bool(reward) == (offset == 0), (sid, offset, reward)
                store(state)
            fast = {'好感':'危机并肩_实质破局','商业嗅觉':'商业_权力博弈','积分':'日常_情感共振'}[key]
            assert advance(fast, 2)['tasks']['pending_items'], sid
            store(state)
            normal = {'好感':'基础安抚','商业嗅觉':'商业_信息获取','积分':'日常_温和累进'}[key]
            for step in range(1, 7):
                updated = advance(normal, step + 1)
                if updated['tasks']['pending_items']:
                    break
                assert updated['panels'][who][key] < limit
            assert len(updated['tasks']['pending_items']) == len(updated['tasks']['history']) == 1, (sid, updated['tasks'])
            assert updated['panels'][who][key] >= limit
            if key == '积分':
                updated['panels'][who][key] = 0
                store(updated)
            def request(rid):
                return dict(request_id=rid, save_epoch=service._save_epoch(),
                            base_revision=rr._revision(service.store._files()))
            body = request(f'claim-{index}')
            assert not api('task/claim', body)['replayed']
            after = read()
            assert not after['tasks']['pending_items'] and len(after['items']['active']) == 1
            assert api('task/claim', body)['replayed']
            api('task/claim', request(f'empty-{index}'), 400)
            assert read()['items'] == after['items']
            print('N00', sid, key, start, limit, 'fast=1', 'normal=', step, 'PASS', flush=True)
        return

    sid = 'nianwei_rain_studio'
    first = new(sid, 'initial')
    st, mem, _ = ss.load_bundle(root)
    assert (st['version'], mem['version']) == (4, 3) and not first.get('slot')
    assert api('live')['save_epoch'] == first['save_epoch']
    assert api('prologues')['can_reroll']
    assert not st['mechanics']['achievements']
    print('P02.1 fresh and replay PASS', flush=True)
    name = '徐念薇'
    record = dict(id='sample', actor=name, goal='paper', round=2)
    st['mechanics']['achievements'] = [record, dict(record, round=3), dict(record, actor='未知')]
    st['mechanics']['specializations'] = dict(owned=['compare', 'compare', None], equipped='compare')
    cue = dict(round=2, message_index=0, initiator=name, anchor_id='A0001')
    st['intimate']['cue_sources'][name] = dict(xu_wrist_interlace=cue, shen_foot_echo=cue)
    st['intimate']['cue_sources']['苏婉青'] = dict(su_lip_finger=cue)
    store(st)
    st = read()
    assert st['mechanics']['achievements'] == [record]
    assert st['mechanics']['specializations'] == dict(owned=['compare'], equipped='compare')
    assert st['intimate']['cue_sources'][name] == {'xu_wrist_interlace': cue}
    assert not st['intimate']['cue_sources']['苏婉青']
    assert not st['intimate']['body_cues'][name]
    print('P02.2 normalized records PASS', flush=True)
    slot = api('saves/snapshot', dict(save_epoch=first['save_epoch'], label='case'))['slot']['id']
    cleaner.stage_undo_snapshot(root, 'test-undo', current_round=2)
    st['mechanics']['achievements'].clear()
    store(st)
    cleaner.promote_undo_snapshot(root, 'test-undo')
    undo = dict(save_epoch=first['save_epoch'], request_id='undo-1', confirm='undo_last_turn')
    undone = api('undo', undo)
    assert undone['save_epoch'] != first['save_epoch'] and api('undo', undo)['replayed']
    assert read()['mechanics']['achievements'] == [record]
    print('P02.3 undo and replay PASS', flush=True)
    again = new(sid, 'again')
    assert not read()['mechanics']['achievements'] and not cleaner.list_undo_snapshots(root)
    restore = dict(slot_id=slot, save_epoch=again['save_epoch'], request_id='restore-1', confirm='restore_save')
    restored = api('saves/restore', restore)
    assert restored['save_epoch'] != again['save_epoch'] and api('saves/restore', restore)['replayed']
    assert read()['mechanics']['achievements'] == [record]
    assert read()['intimate']['cue_sources'][name]['xu_wrist_interlace'] == cue
    print('P02.4 slot and restore PASS', flush=True)
    before = service.store._files()
    with patch.object(cleaner, 'create_save_slot', side_effect=OSError('disk full')):
        reject(lambda: cleaner._reset_files(root, request_id='failed'), RuntimeError)
    assert before == service.store._files() and restored['save_epoch'] == service._save_epoch()
    with patch.object(cleaner, 'copy_saved', side_effect=lambda src, dest: None):
        reject(lambda: cleaner._reset_files(root, request_id='copy-error'), RuntimeError)
    assert before == service.store._files()
    print('P02.5 backup failure and corrupt copy PASS', flush=True)
    for key, ver in [(ss.SAVE_STATE_PATH, 3), (ss.SAVE_STATE_PATH, 5), (ss.MEMORY_STORE_PATH, 4),
                     (ss.MEMORY_STORE_PATH, None), (ss.SAVE_STATE_PATH, None)]:
        bad = dict(before)
        bad[key] = rr._json({'version': ver}) if ver else None
        reject(lambda: ss.load_bundle(root, bad), ss.IncompatibleSaveVersionError)
    print('P02.6 schema and incomplete pairs PASS', flush=True)
    legacy = dict(read(), version=3)
    service.store._commit_files({ss.SAVE_STATE_PATH: rr._json(legacy)})
    menu = api('prologues')
    assert menu['incompatible'] and not menu['can_reroll']
    assert api('live', expected=409)['code'] == 'incompatible_save'
    api('new-game', dict(save_epoch=menu['save_epoch'], request_id='blocked', confirm='new_game', reroll_only=True), 409)
    reject(lambda: cleaner._reset_files(root, keep_backup=False), RuntimeError)
    assert json.loads((root / ss.SAVE_STATE_PATH).read_bytes())['version'] == 3
    fresh = new(sid, 'fresh')
    old_id = fresh['slot']['id']
    assert next(item for item in api('saves')['slots'] if item['id'] == old_id)['incompatible']
    reject(lambda: cleaner.restore_save_slot(root, old_id), ss.IncompatibleSaveVersionError)
    assert fresh['save_epoch'] == service._save_epoch() and read()['version'] == 4
    print('P02.7 old save protected PASS', flush=True)
    api('new-game', dict(save_epoch=menu['save_epoch'], request_id='stale', confirm='new_game'), 409)
    assert read()['version'] == 4
    new('zhiyun_rain_aftermath', 'switch', True)
    assert api('prologues')['current']['scenario_id'] == 'zhiyun_rain_aftermath'
    print('P02.8 stale epoch and free reroll PASS', flush=True)


def check_actions(root):
    import itertools
    import injection_core as ic
    import save_store as ss
    import story_progression as sp
    import interaction_runtime as ir
    import round_runtime as rr
    from copy import deepcopy
    assert all(Path(m.__file__).resolve().parent==root for m in (ss,ic,sp,ir,rr))
    shen,xu,su,host = '沈知韫','徐念薇','苏婉青','徐志北'
    people = [shen,xu,su]
    cues = {h:[c['id'] for c in ss.HEROINE_BODY_CUES[h]] for h in people}

    def msg(t,s='',k=None):
        return dict(text=t, speaker=s, kind=k or ('action' if s else 'narration'))

    def step(lines,cast=people,state=None,category='C',player='我坐下。'):
        state = state or ss.default_state()
        it = state['intimate']
        it['body_cues'] = deepcopy(cues)
        it['cue_sources'] = {h:{cid:dict(round=1,message_index=0,initiator=host) for cid in ids} for h,ids in cues.items()}
        facts = ic.action_facts(lines,cast,player_input=player)
        notes = []
        meta = ic.advance_intimate_state(state,{},active_cast=cast,category=category,
            facts=facts,calc_notes_out=notes,player_input=player,
            prose_text='\n'.join(m['text'] for m in lines))
        delta = [(state['panels'][h]['欲望'],it['wetness'][h],it['control'][h]-ss.DEFAULT_HEROINE_CONTROL[h],
                  sum(it['body_dev'][h].values())) for h in people]
        return facts,meta,state,notes,delta

    zero = (0,0,0,0)
    hit = (5,6,0,0)
    scenarios = [
        (msg('徐念薇看见沈知韫的脖颈。',xu),[zero]*3),
        (msg('柜子里有高跟鞋。'),[zero]*3),
        (msg('没有碰她的脚踝。',host),[zero]*3),
        (msg('我轻触沈知韫的脚踝。'),[hit,zero,zero]),
        (msg('徐志北按住徐念薇的后颈。'),[zero,hit,zero]),
        (msg('我轻抚苏婉青的唇角。'),[zero,zero,hit]),
        (msg('我轻触沈知韫的足踝和徐念薇的腕骨。'),[hit,hit,zero]),
        (msg('我轻吻沈知韫的脚踝和徐念薇的手腕。'),[(5,18,0,5),(5,18,0,5),zero]),
        (msg('我按住徐念薇的颈后。'),[zero,hit,zero]),
        (msg('我轻触沈知韫的耳垂。'),[hit,zero,zero]),
        (msg('我轻触苏婉青的锁骨。'),[zero,zero,hit]),
    ]
    for line,expected in scenarios:
        for cast in itertools.permutations(people):
            facts,meta,state,notes,actual=step([line],cast)
            assert actual==expected,(line,cast,actual,expected)
            assert [state['intimate']['body_cue_cooldown'][h] for h in people]==[int(x!=zero) for x in expected]
        print(line['text'],actual,flush=True)
    print('A1 11 x 6 orders PASS',flush=True)
    for speaker in people+[host,'']:
        for txt in ['徐念薇望向沈知韫的后颈。','沈知韫的脖颈露在衣领外。','我看见沈知韫的耳垂。']:
            assert step([msg(txt,speaker)])[-1]==[zero]*3
    for txt in ('我没有碰她的脚踝','我没碰她的脚踝','我差点吻了她的脚踝','我想摸她的脚踝','我打算轻吻她的脚踝',
                '如果我碰她的脚踝','上次我吻了她的脚踝','我说过我吻了她的脚踝','她说我按住她的脚踝',
                '我看着她的脚踝','我握住她脚踝上的鞋带','我伸手检查她脚踝上的伤口','镜头里写着“我吻了她的脚踝”',
                '我轻触徐念薇的脚踝','我吻了沈知韫照片上的脚踝','如果她答应，我就吻她的脚踝','我碰了她的脚踝吗？'):
        facts,meta,state,_,delta=step([msg(txt)], [shen])
        assert delta==[zero]*3 and not meta['body_acts_used'],(txt,facts,delta)
    for kind in ('dialogue','thought'):
        assert step([msg('我轻吻沈知韫的脚踝。',host,kind)])[-1]==[zero]*3
    assert step([msg('我轻触她的脚踝。')])[-1]==[zero]*3
    assert step([msg('我轻触她的脚踝。')],[shen])[-1]==[hit,zero,zero]
    assert step([msg('我轻触沈知韫的脚踝。')],[])[-1]==[zero]*3
    assert step([msg('我坐下。')],player='轻吻沈知韫的脚踝')[-1]==[zero]*3
    assert not ic.detect_body_cue_triggers('我轻吻沈知韫的脚踝','',cues,people)
    assert not ic.infer_body_acts_from_prose('没有碰她的脚踝',{},explicit_acts={shen:['foot']})
    print('A2 attribution, negative contexts, object, dialogue, thoughts, ambiguity PASS',flush=True)
    lines=[msg('徐念薇主动把自己的手腕贴上我的掌心。',xu)]
    facts,meta,_,_,delta=step(lines)
    assert len(facts)==1 and facts[0]['initiator']==xu and facts[0]['region']=='手腕' and delta==[zero,hit,zero]
    assert meta['cue_triggered'][0]['initiator']==xu
    evidence=step([msg('苏婉青看见徐志北轻触沈知韫的脚踝。')])[0]
    assert evidence[0]['observers']==[su] and evidence[0]['heroine']==shen
    lines=[msg('我轻触沈知韫的脚踝。'),msg('我碰了沈知韫的足踝。'),msg('我又轻触沈知韫的脚踝。')]
    facts,meta,state,_,delta=step(lines)
    assert [r['result'] for r in facts]==['confirmed','duplicate','confirmed'] and len(meta['cue_triggered'])==1
    assert delta==[hit,zero,zero]
    assert not step(lines,state=state)[1]['cue_triggered'] and state['intimate']['body_cue_cooldown'][shen]==0
    assert step(lines,state=state)[1]['cue_triggered']
    print('A3 initiative, witness, deduplication, order, cooldown PASS',flush=True)
    stop=msg('停一下。',shen,'dialogue')
    before=msg('我轻触沈知韫的脚踝。')
    later=msg('我又吻了沈知韫的耳垂。')
    st=ss.default_state();st['intimate']['scene_active']=True
    facts,meta,state,_,delta=step([before,stop,later],state=st)
    assert delta==[hit,zero,zero] and not state['intimate']['scene_active'] and facts[-1]['result']=='blocked'
    assert step([stop,before])[-1]==[zero]*3
    assert step([before],player='停一下')[-1]==[zero]*3
    assert step([before,msg('其实我没有碰沈知韫的脚踝。')])[-1]==[zero]*3
    assert step([before,msg('我没有再碰沈知韫的脚踝。')])[-1]==[hit,zero,zero]
    assert step([msg('沈知韫抽回手。'),before])[-1]==[zero]*3
    print('A4 stop, correction, preserved prior fact PASS',flush=True)
    pos='沈知韫主动握住我的下身。'
    assert ic.detect_male_direct_stim(pos)['service'] and step([msg(pos)])[2]['intimate']['host_phys']['climax']>0
    for txt in ('沈知韫没有握住我的下身。','上次沈知韫握住我的下身。','沈知韫握住徐承邺的下身。','沈知韫说起手交。'):
        assert not any(ic.detect_male_direct_stim(txt).values()),txt
    assert not step([stop,msg(pos)])[2]['intimate']['host_phys']['climax']
    assert not ic.detect_male_direct_stim('我轻吻她的脚踝。')['core']
    print('A5 direct stimulus PASS',flush=True)
    for tier,active,rank,expected in [('A',False,1,0),('B',False,2,0),('A',True,1,1),('A',True,2,0),
                                      ('B',True,2,2),('B',True,3,0),('C',False,3,3),('C',False,4,4)]:
        text=['','我轻触沈知韫的耳垂','我亲吻沈知韫的嘴唇','我吮吸沈知韫的乳头','我进入沈知韫的体内'][rank]
        facts=ic._prose_facts(text)
        tag=ic._event_tag(f'SHAME_{rank:02d}')
        assert sp._admit_tags(ic,[tag],shen,text,facts,tier,active)==([tag] if expected else []),(tier,text,facts)
        assert not sp._admit_tags(ic,[tag],xu,text,facts,tier,active)
    assert not sp._admit_tags(ic,['刺激_物理'],shen,'碰她的脚踝',ic._prose_facts('我没有碰她的脚踝',[shen]),'C',False)
    print('A6 intensity and tag scope PASS',flush=True)
    for follow,expected in [([],False),([msg('你好吗？',host,'dialogue')],False),([msg('沈知韫坐下来休息。')],False),
                            ([msg('我递给沈知韫温水。'),msg('不用，我自己来。',shen,'dialogue')],False),
                            ([msg('我递给沈知韫温水。'),msg('苏婉青接过温水。')],False),
                            ([msg('我递给沈知韫温水。'),msg('沈知韫接过水喝了一口。')],True)]:
        st=ss.default_state();st['intimate']['afterglow_window'][shen]['turns']=2;st['panels'][shen]['体力']=98
        facts,meta,state,notes,_=step(follow,state=st,category='A')
        assert bool(meta['aftercare_triggered'])==expected,(facts,meta)
        assert state['intimate']['afterglow_window'][shen]['turns']==(2 if expected else 1)
        assert state['panels'][shen]['体力']==100 and meta['natural_recovery'][shen]['effective']==2
    assert meta['aftercare_triggered'][0]['credits']['体力']['effective']==0
    print('A7 rest, refusal and accepted care PASS',flush=True)
    st=ss.default_state();st['panels'][shen]['欲望']=99;st['intimate']['control'][shen]=100
    old=deepcopy(st);facts,meta,st,notes,_=step([before],state=st)
    bill=meta['cue_triggered'][0];changes,state_notes=sp.collect_state_deltas(old,st,intimate_meta=meta)
    assert bill['credits']['欲望']['effective']==1 and '天平' not in bill['credits'] and st['intimate']['control'][shen]==100
    assert bill['text'] in {n['text'] for n in notes} & {n['text'] for n in state_notes} and '封顶' in bill['text']
    assert any(d['attribute']=='湿润' and d['delta']==bill['credits']['湿润']['balance'] for d in changes)
    st=ss.default_state();st['intimate']['body_dev'][shen]['foot']=99
    meta=step([msg('我轻吻沈知韫的脚踝。')]*2,state=st)[1]
    assert len(meta['body_credits'])==1 and meta['body_credits'][0]['effective']==1
    assert len(ic.infer_body_acts_from_prose('我轻吻沈知韫的脚踝。我亲吻沈知韫的嘴唇。我摩挲沈知韫的胸口。',{})[shen])==2
    print('A8 caps, bills, two-zone limit PASS',flush=True)
    op=dict(code='transfer_item',recipient=shen,item_id='ITEM-001',wear_after=True)
    for txt,expected in [('沈知韫收下礼盒。','accepted'),('沈知韫把礼盒退回给徐志北。','returned'),('沈知韫拒收礼盒。','rejected'),
                         ('沈知韫先放在手边。','pending'),('沈知韫接过礼盒，随后退还给我。','returned'),
                         ('沈知韫收下礼盒，但没有穿上。','accepted'),('沈知韫收下礼盒，换上了。','worn'),('沈知韫接过水杯。','unconfirmed'),
                         ('徐念薇收下礼盒。','unconfirmed'),('沈知韫没有收下礼盒。','rejected'),('沈知韫打算收下礼盒。','unconfirmed')]:
        outcome=sp._gift_outcome(op,{}, {},[msg(txt)])
        assert outcome['result']==expected,(txt,outcome)
        for lv in (0,4):
            assert sp._is_transfer_gift_rejected(op,{}, {},[msg(txt)],coy_chars=[shen],target_passive=lv)!=outcome['transferred']
    assert sp._gift_outcome(op,dict(gift_rejected=True),{},[msg('沈知韫收下礼盒。')])['result']=='conflict'
    assert not sp._gift_outcome(op,{}, {},[msg('我会收下礼盒。',shen,'dialogue')])['transferred']
    assert not sp._gift_outcome(op,{}, {},[msg('沈知韫接过礼盒。')],item_name='茶礼',require_name=True)['transferred']
    print('A9 gift result, object binding, passive and conflict PASS',flush=True)
    catalog=json.loads((root/'txt文件/系统商城目录.json').read_text())['items']
    clothing=[x for x in catalog if x.get('system_effect','').startswith('aura:')]
    assert len(clothing)==10
    for item in clothing:
        st=ss.default_state();st['items']['delivered']=[ss.normalize_item_dict(dict(item,id='ITEM-001',target=shen,status='已交付'))]
        st=ss.normalize_state(st)
        def level():
            return ic.collect_passive_aura_map(st,active_cast=people)[0].get(shen,0)
        assert not level(),item['name']
        owned=st['intimate']['wardrobe'][shen]['owned'][0]
        eq=ic.equip_wardrobe_item(st,shen,owned['id'])
        assert level()>0 and not ic.collect_passive_aura_map(st,active_cast=[])[0],item['name']
        ic.unequip_wardrobe_slot(st,shen,eq['slot'])
        assert not level(),item['name']
    print('A10 10 wearable auras in storage / worn / removed PASS',flush=True)
    for txt in ['我摸了摸沈知韫脚踝旁的高跟鞋','我伸手要吻沈知韫的脚踝','我亲手给沈知韫的脚踝上药',
                '我没有碰沈知韫的脚踝，只提起她的耳垂','我看着沈知韫的耳后，想象我亲吻她的脚踝']:
        assert step([msg(txt)])[-1]==[zero]*3,txt
    assert step([msg('我按住徐念薇的后颈，又轻轻按了按沈知韫的耳后')])[-1]==[hit,hit,zero]
    assert step([msg('我没有碰沈知韫的脚踝，只轻触徐念薇的手腕')])[-1]==[zero,hit,zero]
    assert step([msg('我轻触沈知韫的脚踝但没有碰徐念薇的手腕')])[-1]==[hit,zero,zero]
    assert step([msg('沈知韫的脚踝被徐志北握住')])[0][0]['initiator']==host
    assert step([msg('我轻触沈知韫的脚踝，沈知韫说“停一下”，我随后再吻她的脚踝')])[0][-1]['result']=='blocked'
    assert len(step([msg('我轻触沈知韫的脚踝，随后又轻触她的脚踝')])[0])==2
    assert step([msg('我给沈知韫递了杯水，沈知韫喝了一口')])[0][-1]['result']=='accepted'
    assert not sp._admit_tags(ic,['刺激_视觉'],shen,'沈知韫目光停在柜中的高跟鞋上',
                ic._prose_facts('沈知韫目光停在柜中的高跟鞋上'),'A',False)
    print('A11 ellipsis, passive voice, quoted stop, intention and nearby objects PASS',flush=True)
    facts,meta,st,_,_=step([msg('沈知韫洗了个澡，徐念薇没有洗澡。'),msg('苏婉青喝了一杯红酒。')])
    assert set(meta['washed_heroines'])=={shen}
    assert st['intimate']['tipsy_turns'][su]>0 and not st['intimate']['tipsy_turns'][xu]
    facts,meta,st,_,_=step([msg('我坐下。')],player='沈知韫洗澡，徐念薇喝了一杯红酒')
    assert not meta['washed_heroines'] and not any(st['intimate']['tipsy_turns'].values())
    facts,meta,_,_,_=step([msg('我轻触沈知韫的脚踝，随后又轻触她的耳垂。')])
    assert [r['result'] for r in meta['cue_decisions']]==['credited','covered']
    print('A12 targeted wash, drink and covered follow-up PASS',flush=True)
    for who,defs in ss.HEROINE_BODY_CUES.items():
        for cue in defs:
            snippet=cue['snippet']
            assert not step([msg('我坐下。')],[who],player=snippet)[1]['cue_triggered']
            replay=step([msg(snippet,host)],[who])[1]['cue_triggered']
            assert [r['id'] for r in replay]==[cue['id']],(cue,replay)
    assert step([msg('我轻触沈知韫的脚踝就停下。')])[-1]==[hit,zero,zero]
    assert step([msg('我握住徐念薇的手腕扶她站稳。')])[-1]==[zero]*3
    assert step([before],player='我不碰沈知韫的脚踝。')[-1]==[zero]*3
    assert step([msg('徐念薇主动扣住我的手腕。')])[0][0]['target']==host
    print('A13 six drafts vs actual actions, same-clause stop, ordinary help and player veto PASS',flush=True)


def check_transactions(root, *, relations=False):
    from types import SimpleNamespace
    import interaction_runtime as ir
    import round_runtime as rr
    import story_progression as sp
    import save_store as ss
    from copy import deepcopy
    store = rr.RoundStore(root)
    service = SimpleNamespace(root=root, store=store)
    assert root == Path.cwd() == store.root and root in store.runtime.parents
    state = ss.default_state()
    name = '沈知韫'
    state['intimate']['cue_sources'][name]['shen_foot_echo'] = dict(round=1,message_index=0,initiator='徐志北')
    state['intimate']['body_cues'][name] = ['shen_foot_echo']
    state['intimate']['body_dev'][name]['foot'] = 50
    state['intimate']['present_actors'] = [name]
    state['panels'][name]['被动'] = 4
    if relations:
        state['panels'][name].update(好感=100,堕落=30,羞耻=65)
        state['intimate'].update(privacy='locked_private',room_confirmed=True)
        state['intimate']['control'][name]=16
    state['items']['active'] = [ss.normalize_item_dict(dict(id='ITEM-001', name='茶礼盒', quantity=1, giftable=True, preferred_by=[name], grade='T2',
        system_effect='buff:舒缓:2:L1:medical:actor:舒缓疲惫'))]
    state['items']['active'] += [ss.normalize_item_dict(dict(id=f'ITEM-00{n}', name=gift, quantity=1,
        giftable=True, preferred_by=[name], grade='T2')) for n,gift in [(2,'蓝丝巾'),(3,'白丝巾')]]
    ss.save_bundle(root, state, ss.default_memory_store(prologue_active=False), ss.default_recent(), data_dict={})
    tasks = {'jobs': {}, 'latest': ''}
    decision = dict(prompt='接下来怎么做', options=[dict(id=k, text=v) for k,v in zip('ABC', ['坐下','倒茶','轻吻沈知韫的脚踝'])])

    def prepare(key, text, messages, op=None, events=None, scene=None, cat='A'):
        files = store._files()
        row = ir.segment(root, files)
        if row:
            store._write_playback(dict(version=1, segment_id=row['id'], revealed=len(row['messages']), completed=True))
            files = store._files()
        sel = dict(segment_id=row['id'] if row else '', option_id='CUSTOM' if row else 'BEGIN')
        job = dict(request_id=key, action=text, selection=sel)
        cost = sp.quote(root, files, sel, text, op)
        held = sp.reserve(service, tasks, job, files, cost)
        job['status'] = 'validating'
        sp.commit_tasks(store, held, tasks)
        cond = dict(intensity=cat, effective_progress=False, scene='徐家主宅', npc=name, action_changed=True, stress_signals=0, breakout_triggered=[])
        res = dict(category=cat if row else 'SYSTEM', basis='依照现场行动', clock=dict(day=1,time='12:05',basis='同一时刻'),
                   memory=dict(fact=messages[0]['text']), events=events or [], sleep=dict(kind='none', start=None,evidence=''),
                   conditions=cond if row else None, task=None, items=[], scene_state=scene)
        req = dict(schema_version=3, entry_mode='live_interaction', request_id=key, base_revision=job['working_revision'],
                   input=text,messages=messages,operation=op,handoff='',decision=decision,selection=sel,resolution=res,
                   audit=dict(required_reads_verified=True,origin='player_action',reservation=deepcopy(job['reservation'])))
        return req, job

    def narr(text):
        return dict(kind='narration',speaker='',text=text)

    def result():
        return json.loads(store._files()['data.json'])['last_settlement']

    req, _ = prepare('begin','继续当前剧情',[narr('沈知韫坐在窗前。')])
    store.submit(req)
    op = dict(code='transfer_item', recipient=name, item_id='ITEM-001')
    if relations:
        scene = dict(present_actors=[name], privacy='locked_private')
        def submit(key, action, msg, *, events=None, operation=None, tier='A'):
            req, _ = prepare(key,action,[msg],operation,events,dict(scene),tier)
            held = store._files()
            store.submit(req,dry_run=True)
            assert held == store._files()
            receipt = store.submit(req)
            files = store._files()
            fresh = rr.RoundStore(root)
            replay = fresh.submit(req)
            assert replay['replayed'] and receipt['revision']==replay['revision'] and files==fresh._files()
            world = ir.view(fresh)
            state = ss.load_bundle(root)[0]
            return state, state['npc_mind'][name]['relations'], {o['id'] for o in world['relation_options'][name]['options']}
        def say(text):
            return dict(kind='dialogue',speaker=name,text=text)
        st,hist,opts = submit('paired','一起核对报价。',narr('沈知韫和徐志北一起核完了报价。'))
        assert hist['shared']['报价']==st['runtime']['memory_round'] and 'recall' in opts,(hist,opts,st['runtime']['memory_round'])
        st,hist,opts = submit('broken','说起报价。',say('你在报价这件事上失约了。'))
        issue = hist['pending']['报价']
        assert 'repair_报价' in opts and 'recall' not in opts
        st,hist,opts = submit('gift','把茶礼盒送给沈知韫。',narr('沈知韫收下了茶礼盒。'),operation=op)
        assert result()['gift_results'][0]['transferred'] and hist['pending']['报价']==issue
        st,hist,opts = submit('repaired','把报价核对经过说明白。',say('我确认报价的误会已澄清。'))
        assert 'pending' not in hist and 'recall' in opts
        print('R19 actual submission, issue, accepted gift, repair and replay PASS',flush=True)
        tag = '主动破锁_30阶梯'
        text = '沈知韫主动把自己的手腕贴上我的掌心。'
        ev = dict(group='depravity_events',target=name,tags=[tag],evidence=text[:-1])
        st,hist,opts = submit('pause','停一下。我坐下。',narr(text),events=[ev],tier='C')
        assert '玩家暂停' in hist['pending'] and 'lead' not in opts and st['panels'][name]['堕落']==30
        st,hist,opts = submit('paused','我坐下。',narr(text),events=[ev],tier='C')
        assert st['panels'][name]['堕落']==30 and '接触' not in hist['shared'] and 'resume' in opts
        draft=next(o['snippet'] for o in ir.view(store)['relation_options'][name]['options'] if o['id']=='resume')
        st,hist,opts = submit('resume',draft,narr('徐志北摊开手掌。'))
        assert 'pending' not in hist and 'lead' in opts,(hist,opts)
        st,hist,opts = submit('stage','我摊开手掌等她。',narr(text),events=[ev,ev],tier='C')
        assert st['mechanics']['depravity_unlocked_caps'][name]==60 and st['panels'][name]['堕落']==35,(result()['events'],hist)
        assert 'revisit' in opts and '接触' in hist['shared'] and result()['events']['depravity_events'][name]==[tag]
        print('R20 player pause, resumption, duplicate event, paid milestone and replay PASS',flush=True)
        return
    req, _ = prepare('decline','把茶礼盒送给沈知韫',[narr('沈知韫把茶礼盒退回给徐志北。')],op)
    store.submit(req)
    assert result()['gift_rejected']['result'] == 'returned' and not result()['gift_buff_triggered']
    assert ss.load_bundle(root)[0]['items']['active'][0]['quantity'] == 1
    assert not result()['gift_bonuses'] and not result()['intimate_meta']['cue_triggered']
    print('T1 BEGIN + rejected gift, stock and buffs PASS',flush=True)
    neg = '徐志北没有碰沈知韫的脚踝。'
    def event(group,*tags):
        return dict(group=group,target=name,tags=list(tags),evidence='碰沈知韫的脚踝')
    fake = [event('shame_events','C烈度_重度'),event('ds_events','刺激_物理','刺激_视觉','高潮_轻度累积')]
    req, _ = prepare('neg','我坐下。',[narr(neg)],events=fake,
        scene=dict(body_acts={name:['foot']},host_release=True,intimate_active=True,present_actors=[name]))
    store.submit(req)
    bill = result()
    assert not bill['events']['shame_events'].get(name) and not bill['events']['ds_events'].get(name),bill['events']
    assert not bill['intimate_meta']['cue_triggered'] and not bill['intimate_meta']['body_acts_used']
    assert not ss.load_bundle(root)[0]['intimate']['scene_active']
    print('T2 invalid tags, unselected option, false scene entry PASS',flush=True)
    msg = [narr('沈知韫收下了茶礼盒。'), narr('徐志北轻吻沈知韫的脚踝。')]
    ev = [dict(group='shame_events',target=name,tags=['C烈度_轻度'],evidence=msg[1]['text'][:-1])]*2
    def start():
        return prepare('retry','送沈知韫茶礼盒并轻吻她的脚踝。',msg,op,ev,
                       dict(present_actors=[name],body_acts={name:['foot','chest']}),'C')
    before = store._files()
    req, job = start()
    held = store._files()
    store.submit(req,dry_run=True)
    assert store._files()==held and 'retry' not in store._ledger()['receipts']
    print('T3 preview leaves held snapshot unchanged PASS',flush=True)
    publish = store._publish
    attempts = []
    def break_once(values):
        if not attempts:
            attempts.append(True)
            publish({k:v for k,v in values.items() if k != 'data.json'})
            raise OSError('injected partial write')
        publish(values)
    with patch.object(store,'_publish',break_once):
        try:
            store.submit(req)
        except OSError as exc:
            assert 'injected' in str(exc)
        else:
            raise AssertionError('missing failure')
    assert attempts and store._files()==held and 'retry' not in store._ledger()['receipts']
    sp.refund(service,tasks,job,'failed','injected')
    assert before==store._files() and job['reservation']['status']=='refunded'
    print('T4 partial publication rollback and refund PASS',flush=True)
    req, _ = start()
    receipt = store.submit(req)
    committed = store._files()
    replay = rr.RoundStore(root).submit(req)
    assert replay['replayed'] and replay['revision']==receipt['revision'] and committed==store._files()
    bill=result()
    final=ss.load_bundle(root)[0]
    assert len(bill['gift_results']) == len(bill['gift_bonuses']) == len(bill['gift_buff_triggered']) == 1
    assert bill['gift_results'][0]['transferred'] and len(final['items']['active'])==2 and len(final['items']['delivered'])==1
    assert len(bill['intimate_meta']['body_credits'])==len(bill['intimate_meta']['cue_triggered'])==1
    assert bill['intimate_meta']['body_acts_used']=={name:['foot']}
    assert bill['events']['shame_events'][name]==['C烈度_轻度']
    assert bill['stamina_before'] - bill['net_cost']==bill['stamina_after']
    assert bill['action_evidence']['request_id']=='retry' and bill['action_evidence']['facts'][0]['message_index']==1
    assert final['intimate']['body_cue_cooldown'][name]==1
    assert bill['intimate_meta']['cue_triggered'][0]['text'] in {n['text'] for n in bill['state_notes']} & {n['text'] for n in bill['calc_notes']}
    assert ir.segment(root, committed)['settlement']==bill
    ir.view(store,committed)
    assert committed==store._files()
    print('T5 retry, reload, replay, read-only view, cost, inventory, cooldown and receipt PASS',flush=True)
    actions = [dict(op,item_id=i) for i in ('ITEM-002','ITEM-003')]
    batch = dict(code='batch_item_actions',actions=actions)
    msg_batch = [narr('沈知韫收下蓝丝巾。'),narr('沈知韫把白丝巾退回给徐志北。')]
    req, _ = prepare('batch','把蓝丝巾和白丝巾送给沈知韫。',msg_batch,batch)
    store.submit(req)
    bill=result()
    final=ss.load_bundle(root)[0]
    assert [g['result'] for g in bill['gift_results']]==['accepted','returned'],bill['gift_results']
    assert [x['id'] for x in final['items']['active']]==['ITEM-003']
    assert [g['item_id'] for g in bill['gift_bonuses']]==['ITEM-002']
    print('T6 two gifts, mixed outcomes, separate credits PASS',flush=True)
    service._blob = lambda key,suffix: store.runtime / (key+suffix)
    prose = '[N]徐志北没有碰沈知韫的脚踝。\n---DECISION---\nPROMPT:接下来怎么做\nA:坐下\nB:倒茶\nC:轻吻沈知韫的脚踝'
    cp = dict(foreground_text=prose,base_audit=dict(api='agy_local_worker',snapshot_message_timestamp=2,
        outcome=dict(type='committed',status='completed',userMessageTimestamp=1,assistant=dict(messageTimestamp=2))))
    frozen=store._files()
    stamp=dict(base_revision=rr._revision(frozen),save_epoch='isolated')
    assert ir.save_stage1_checkpoint(service,'draft',stamp,{},cp)
    assert ir.load_stage1_checkpoint(service,'draft',stamp)['foreground_text']==prose
    assert ir.load_stage1_checkpoint(service,'draft',dict(stamp,save_epoch='other')) is None
    ir.clear_stage1_checkpoint(service,'draft')
    assert store._files()==frozen
    print('T7 synthetic foreground checkpoint and stale epoch PASS',flush=True)
    req, job=prepare('dual','我坐下。',[narr(neg)],events=fake,
        scene=dict(body_acts={name:['foot']},host_release=True,intimate_active=True,present_actors=[name]))
    checks=dict(intent='玩家坐下',knowledge='同室',action='未触碰',pace='短暂停顿')
    settlement=dict(operation=None,handoff='',checks=checks,resolution=req['resolution'])
    single,_=ir.normalize_dual_stage(service,{},dict(settlement,messages=req['messages'],decision=decision))
    dual,_=ir.normalize_dual_stage(service,{},dict(dual_stage_version=1,foreground_text=prose,settlement=settlement),raw_input=req['input'])
    assert ir._accepted_checks(checks,req['input'],req['selection'])['intent'].endswith(req['input'])
    results=[]
    for result_obj in (single,dual):
        candidate=dict(req,messages=result_obj['messages'],resolution=result_obj['resolution'])
        parsed=sp.resolution(root,store._files(),candidate)
        results.append((parsed['events'],parsed['facts'],parsed['scene_state']))
    assert results[0]==results[1] and not results[0][1] and not any(results[0][0].values()),results
    sp.refund(service,tasks,job,'failed','end of comparison')
    print('T8 dual and single normalized settlement PASS',flush=True)
    current, layers, _=ss.load_bundle(root)
    current['items']['active'].append(ss.normalize_item_dict(dict(id='ITEM-004',name='热敷贴',quantity=2,
        usage_mode='consumable_target',giftable=False,system_effect='buff:舒肩:2:L1:medical:actor:缓和酸痛')))
    ss.save_bundle(root,current,layers)
    treatment = dict(code='use_item',item_id='ITEM-004',target=name)
    for key,text,target,expected,qty in [('unclear','徐志北拿出了热敷贴。','','unconfirmed',2),
                                        ('refused','沈知韫拒绝使用热敷贴。',name,'refused',2),
                                        ('applied','徐志北给沈知韫贴上了热敷贴。',name,'applied',1)]:
        req,_=prepare(key,'给沈知韫使用热敷贴。',[narr(text)],dict(treatment,target=target),scene=dict(present_actors=[name]))
        store.submit(req)
        state=ss.load_bundle(root)[0]
        assert result()['target_item_results'][0]['result']==expected
        assert next(it['quantity'] for it in state['items']['active'] if it['id']=='ITEM-004')==qty
        assert ('舒肩' in str(state['buffs']))==(qty==1)
    print('T9 target item ambiguity, refusal and actual use PASS',flush=True)



def check_relations(root):
    from copy import deepcopy
    from types import SimpleNamespace
    import round_runtime as rr
    import save_store as ss
    import story_progression as sp
    import story_compiler as sc
    import interaction_runtime as ir
    import injection_core as ic
    assert root == Path.cwd() and all(Path(m.__file__).resolve().parent == root for m in (ss, sp, rr, sc, ir, ic))
    store = rr.RoundStore(root)
    engine = rr._engine(root, root)
    h, x, u, rival = '沈知韫', '徐念薇', '苏婉青', '徐承邺'
    private = 'locked_private'

    def save(state):
        ss.save_bundle(root, state, ss.default_memory_store(prologue_active=False), ss.default_recent(), data_dict={})

    def base():
        state = ss.default_state()
        state['intimate'].update(present_actors=[h], privacy=private)
        state['intimate']['control'][h] = 16
        state['panels'][h].update(好感=100, 羞耻=65, 欲望=65, 体力=35, 被动=4)
        state['mechanics']['host_skills'] = ['social_insight']
        return state

    def view(state, who=h):
        save(state)
        return ir.view(store)['relation_options'][who]

    def choices(state, who=h):
        return {v['id']: v['label'] for v in view(state, who)['options']}

    def rows(text, speaker='', room=(h,), building=None, kind=None):
        msgs = [dict(kind=kind or ('dialogue' if speaker else 'narration'), speaker=speaker, text=text)]
        facts = engine.action_facts(msgs, room)
        sp._relation_facts(msgs, room, building or room, facts)
        for row in facts:
            if row['kind']=='touch':
                row['eligible'] = engine.permitted_contact(row,'C',False)
        return facts

    def remember(state, text, speaker='', who=h, number=1, **kw):
        sp.advance_npc_mind(state, active_cast=[who], facts=rows(text,speaker,[who]), engine=engine,
                            source_round=number, **kw)
        return state['npc_mind'][who]['relations']

    def advance(st, tags, name=h, group='depravity_events'):
        save(st)
        engine.apply_story_events({group:{name:tags}}, None, 2, active_cast=[name], action_category='B',
                                  physiology_map={}, defer_task=True)
        return ss.load_bundle(root)[0]

    for energy in (100, 35, 34, 15, 0):
        for tipsy in (False, True):
            v = engine.compute_tension_profile(h, cur_aff=100, cur_shame=65, cur_des=65,
                    privacy='thin_wall', cur_sta=energy, tipsy_active=tipsy)
            exp_inhib = 65 - (10 if tipsy else 0) - (8 if 16 <= energy < 35 else 0)
            exp_q = 'coy_tension' if exp_inhib >= 60 else 'yielding'
            assert (v['approach'], v['inhibition'], v['quadrant']) == (68, exp_inhib, exp_q), (energy, tipsy, v)
    # 生理断电(<=15)、重度醉倒与高墙防线(shame>=90 & dep<10)均严禁降低 SIS
    v_heavy = engine.compute_tension_profile(h, cur_aff=100, cur_shame=65, cur_des=65,
            privacy='thin_wall', cur_sta=15, tipsy_active=True, heavy_drunk=True)
    assert (v_heavy['approach'], v_heavy['inhibition'], v_heavy['quadrant']) == (68, 65, 'coy_tension'), v_heavy
    v_hw = engine.compute_tension_profile(h, cur_aff=60, cur_shame=92, cur_des=40, cur_dep=5,
            privacy='thin_wall', cur_sta=25, tipsy_active=True)
    assert v_hw['inhibition'] == 92, v_hw
    print('R01 fatigue and alcohol PASS')
    costs = []
    for energy in (35,34):
        st = base()
        st['panels'][h].update(好感=65,体力=energy,被动=0)
        st['npc_mind'][h]['resentment'] = 30
        st = advance(st,['基础安抚'],group='affection_events')
        engine.advance_intimate_state(st,{'host_events':[engine._event_tag('HOST_10')]},active_cast=[h])
        sp.advance_npc_mind(st,active_cast=[h],action_category='A',pre_values={(h,'体力'):energy})
        costs.append((st['panels'][h]['好感'],st['intimate']['control'][h],st['npc_mind'][h]['resentment']))
    assert costs[0] == costs[1] and costs[0][1:] == (24,18), costs
    print('R02 affection/control/recovery', costs, 'PASS')
    st = base()
    assert 'recall' not in choices(st) and 'discuss' not in choices(st)
    remember(st,'沈知韫和我一起核完了报价。')
    expected = choices(st)
    assert {'discuss','recall','lead','follow','lv4'} <= expected.keys(), expected
    for key in ('issue','public','tired'):
        variant = deepcopy(st)
        if key=='issue':
            remember(variant,'你在报价这件事上失约了。',h)
        elif key=='public':
            variant['intimate']['privacy']='open_public'
        else:
            variant['panels'][h]['体力']=34
        actual = choices(variant)
        print(key, sorted(actual.keys()-expected.keys()),sorted(expected.keys()-actual.keys()))
        assert 'recall' not in actual and 'discuss' not in actual
        assert (key=='issue' and 'repair_报价' in actual or key=='public' and set(actual)=={'later','ask','verify','coordinate'}
                or key=='tired' and set(actual)=={'rest','later'})
    print('R03 three matched comparisons PASS')
    levels = [-100,-45,-44,-16,-15,0,14,15,16,44,45,100]
    labels = ['她稳占上位','她略占主导','势均力敌·危险拉锯','你渐占上风','你主导节奏']
    for ctrl,tier in zip(levels,(0,0,1,1,2,2,2,2,3,3,4,4)):
        st['intimate']['control'][h] = ctrl
        opt = choices(st)
        assert ss.control_tier_label(ctrl)==labels[tier] and ('lv4' in opt)==(ctrl>=16)
        assert opt['follow']==('请她带领' if ctrl<=-16 else '交还节奏' if ctrl>=16 else '一起商量')
    st['intimate']['control'][h]=15
    st['panels'][h]['堕落']=30
    assert view(st)['ready']
    for priv in ss.PRIVACY_LEVELS:
        st['intimate']['privacy']=priv
        assert view(st)['ready']==(priv==private)
    st['intimate'].update(privacy=private,present_actors=[h,x])
    st['presence'][x]['location']='徐家主宅'
    assert not view(st)['ready']
    print('R04 control tiers, alternative gate, crowd and privacy PASS')
    st = base()
    st['panels'][u]['好感']=84
    def soothe(q):
        return advance(q,['基础安抚'],u,'affection_events')
    st = soothe(st)
    assert st['panels'][u]['好感']==85
    st = soothe(st)
    assert st['panels'][u]['好感']==85 and not st['mechanics']['su_affection_85_unlocked']
    st = advance(st,['苏婉青_温柔侵蚀'],u,'affection_events')
    assert st['mechanics']['su_affection_85_unlocked'] and st['panels'][u]['好感']==85
    st = soothe(st)
    assert st['panels'][u]['好感']==86, st['panels'][u]
    st['panels'][u]['好感']=94
    assert soothe(soothe(st))['panels'][u]['好感']==95
    assert engine._task_attr_cap(u,'好感',85,su_85_unlocked=False)==85
    assert engine._task_attr_cap(u,'好感',86,su_85_unlocked=True)==95
    for tag,text,ok in [('苏婉青_真相揭露','我一直替徐承邺留意主宅。',True),('苏婉青_温柔侵蚀','我信任你。',False),
                        ('苏婉青_温柔侵蚀','我愿意把这件私事交给你。',True),
                        ('苏婉青_温柔侵蚀','我信任你吗？',False),('苏婉青_温柔侵蚀','我收下礼物了。',False)]:
        assert bool(sp._admit_tags(ic,[tag],u,text,rows(text,u,[u]),'A',False)) == ok, text
    print('R05 Su cap, task limit, evidence and no banked points PASS')
    st = base()
    for cap, raised in ((30,60),(60,90),(90,100)):
        tag = f'主动破锁_{cap}阶梯'
        st['panels'][h]['堕落'] = cap-1
        st = advance(st,['堕落_背德共谋'])
        assert st['panels'][h]['堕落']==cap and st['mechanics']['depravity_unlocked_caps'][h]==cap
        assert advance(st,['堕落_背德共谋'])['panels'][h]['堕落']==cap
        st = advance(st,[tag])
        assert st['panels'][h]['堕落']==cap+5 and st['mechanics']['depravity_unlocked_caps'][h]==raised
        assert advance(st,[tag])['panels'][h]['堕落']==cap+5
        assert advance(st,['堕落_背德共谋'])['panels'][h]['堕落']==cap+7
        assert st['panels'][h]['羞耻']<=100-int((cap+5)*.60)
    st['panels'][h]['堕落']=100
    assert {'plan','custom','revisit'} <= choices(st).keys() and 'vary' not in choices(st)
    remember(st,'沈知韫主动把自己的手腕贴上我的掌心。')
    assert 'vary' in choices(st)
    print('R06 staged locks and experience-dependent plans PASS')
    for text,ok in [('沈知韫主动把自己的手腕贴上我的掌心。',True),('我轻吻沈知韫的脚踝。',False),
                    ('沈知韫没有主动扣住我的手腕。',False),('沈知韫主动扣住我的手腕制止我。',False)]:
        assert bool(sp._admit_tags(engine,['主动破锁_30阶梯'],h,text,rows(text),'C',False))==ok,text
    for dep,active,drink,stop,ok in [(24,True,0,False,False),(25,True,0,False,True),(30,True,1,False,False),
                                    (30,True,0,True,False),(30,False,0,False,False)]:
        st = base()
        st['panels'][h]['堕落']=dep
        st['intimate']['tipsy_turns'][h]=drink
        fx = rows('我想吻你。',h)
        tags = sp._admit_tags(engine,['主动破锁_30阶梯','主动破锁_60阶梯'],h,'我想吻你',fx,'B',active)
        assert tags
        grouped = dict(affection_events={},ds_events={},shame_events={},depravity_events={h:tags})
        sp._gate_relations(engine,grouped,fx+(rows('停一下。',h) if stop else []),st,'B',active,[])
        assert tags==(['主动破锁_30阶梯'] if ok else []), (tags,stop,fx)
    print('R07 target, veto, sobriety, wrong tier and early tag PASS')
    st = base()
    st['panels'][u].update(好感=99,堕落=99)
    st['mechanics']['su_affection_85_unlocked']='false'
    st['npc_mind'][h]['relations']={'shared':{'私事':True,'任意':2,'报价':2}}
    out = ss.normalize_state(st)
    assert (out['panels'][u]['好感'],out['panels'][u]['堕落'])==(85,30)
    assert out['npc_mind'][h]['relations']=={'shared':{'报价':2}}
    print('R08 malformed caps and provenance PASS')
    st = base()
    remember(st,'你在报价上失约了。',h)
    remember(st,'你在午餐上食言了。',h,number=2)
    sp.apply_impression_rewrite(st,h)
    sp.advance_npc_mind(st,overnight=True,day_crossed=True)
    assert set(remember(st,'谢谢你按约送来画稿。',h)['pending'])=={'报价','午餐'}
    assert remember(st,'我确认报价的误会已澄清。',h)['pending']=={'午餐':2}
    assert 'pending' not in remember(st,'谢谢你按约来吃午餐。',h)
    remember(st,'给我一点空间。',h)
    assert set(choices(st))=={'space'}
    remember(st,'谢谢你给我留了空间。',h)
    assert view(st)['ready']
    remember(st,'停一下。',h)
    assert not view(st)['ready'] and st['npc_mind'][h]['resentment']==0
    remember(st,'可以重新牵手了。',h)
    assert view(st)['ready']
    print('R09 specific repair, pause and reopening PASS')
    st = base()
    ev = {'affection_events':{h:['阻止侵犯_成功']},'ds_events':{h:['消耗_剧烈抗拒']}}
    remember(st,'沈知韫退开。',events=ev,aff_deltas={h:-10})
    assert st['npc_mind'][h]['resentment']==12, st['npc_mind'][h]
    sp.advance_npc_mind(st,active_cast=[h],mind_updates={x:{'impression':'离场私事'}})
    assert not st['npc_mind'][x]['impressions']
    print('R10 single rejection charge, no off-room impression PASS')
    st = base()
    it = st['intimate']
    it['acute_shame'][h]=45
    assert set(choices(st))=={'pause'}
    it['adrenaline_window'][h].update(turns=2,source='biz_clash')
    it['tipsy_turns'][h]=2
    it['public_mask'][h].update(turns=3,reason='aftermath_reunion')
    engine.advance_intimate_state(st,{},scene_state=dict(present_actors=[],privacy='open_public'),active_cast=[],building_cast=[h])
    assert (it['tipsy_turns'][h],it['public_mask'][h]['turns'],it['adrenaline_window'][h]['turns'],it['acute_shame'][h])==(1,2,1,30)
    assert not view(st)['available'] and sp._room_cast([h],None,ss.load_bundle(root)[0]['intimate'],False)==[]
    engine.advance_intimate_state(st,{},scene_state=dict(present_actors=[h],privacy=private),active_cast=[h])
    assert view(st)['ready'] and not it['public_mask'][h]['turns']
    it['tipsy_turns'][h]=2
    it['public_mask'][h].update(turns=3,reason='aftermath_reunion')
    it['adrenaline_window'][h].update(turns=2,source='biz_clash')
    engine.advance_intimate_state(st,{},active_cast=[h],sleep_kind='overnight')
    assert not any([it['tipsy_turns'][h],it['public_mask'][h]['turns'],it['adrenaline_window'][h]['turns'],it['acute_shame'][h]])
    print('R11 temporary effects, empty room, return and overnight PASS')
    st = base()
    pair = h+'->'+x
    def witness(text,room,delta=1):
        fx = rows(text,room=room,building=[h,x])
        engine.advance_intimate_state(st,{},facts=fx,active_cast=room,building_cast=[h,x],scene_state=dict(
            privacy='thin_wall',present_actors=room,inter_heroine_deltas={pair:delta}))
        return st['intimate']['inter_heroine'][pair]
    assert witness('沈知韫猜测徐念薇和徐志北在接吻。',[h,x])==0
    for _ in range(2):
        assert witness('沈知韫隔墙听到徐念薇的低语。',[x])==1
    assert witness('沈知韫看见徐念薇和徐志北接吻。',[x])==1
    assert witness('沈知韫看见徐念薇和徐志北接吻。',[x,h])==2
    assert witness('两人换了座。',[x,h],-1)==2
    assert witness('沈知韫答应替徐念薇保密。',[x,h])==3
    assert not st['intimate']['inter_heroine'][x+'->'+h]
    for room,verb,ok in [([h],'看见',False),([h,rival],'听见',False),([h,rival],'亲眼看见',True)]:
        text = f'徐承邺{verb}沈知韫和徐志北接吻。'
        assert bool(sp._admit_tags(engine,['目击确认'],h,text,rows(text,room=room),'C',True))==ok
    print('R12 directional hearing, sight, cover and surveillance PASS')
    st = base()
    st['intel']['consumed']=['INTEL-002']
    st['panels'][u].update(好感=85,羞耻=0)
    assert not engine._is_su_defected(st['intel'],st['panels'][u])
    st['mechanics']['secrets_unlocked']=['INTEL-002']
    remember(st,'我决定替你掩护，不再给徐承邺报告。',u,u)
    save(st)
    st=ss.load_bundle(root)[0]
    assert engine._is_su_defected(st['intel']) and '反水掩护' in str(ir.view(store)['vigilance'])
    remember(st,'我继续给徐承邺报告。',u,u)
    assert not engine._is_su_defected(st['intel'])
    print('R13 Su allegiance requires an actual decision PASS')
    st = base()
    st['panels']['系统宿主']['商业嗅觉']=100
    st['vigilance']['目标'][h].update(警惕=65,发现=3,动因='亲眼目击异常')
    save(st)
    svc = SimpleNamespace(root=root,store=store,start=lambda:None,_save_epoch=lambda:'epoch',_read=lambda:{'jobs':{}},_expire=lambda _:None)
    req = dict(request_id='witness-pr',base_revision=rr._revision(store._files()),save_epoch='epoch')
    first = sp.suppress_vigilance_pr(svc,req)
    assert not first['receipt']['lock_broken'] and sp.suppress_vigilance_pr(svc,req)['replayed']
    target = ss.load_bundle(root)[0]['vigilance']['目标'][h]
    assert (target['警惕'],target['发现'],target['动因'])==(50,3,'亲眼目击异常'), target
    print('R14 PR floor, sight preserved and replay PASS')
    st = base()
    st['panels'][h]['羞耻']=0
    st['presence'][h]['location']=st['presence']['徐志北']['location']='公司'
    st['intimate']['privacy']='open_public'
    assert 'work' in choices(st)
    world=ir.view(store)
    world.update(npc_mind=st['npc_mind'],mechanics=st['mechanics'])
    brief=sc.compile_state_qualitative_brief(world,root=root)
    assert '工作安排仍有效' in brief and '接受度' not in brief
    world['intimate']['privacy']=private
    assert all(label in sc.compile_state_qualitative_brief(world,root=root) for label in ('私下安排 · 我带','私下安排 · 她带'))
    assert '行程将尽' in sc.compile_state_qualitative_brief(world,root=root,clock={'time':'15:56'})
    world['intimate'].update(present_actors=[],room_confirmed=True)
    assert h+'当下心理' not in sc.compile_state_qualitative_brief(world,root=root)
    print('R15 public identity, appointment cutoff and compiler PASS')
    st = base()
    for text in ['沈知韫推开门。','沈知韫收回手去拿报价。','沈知韫避开视线。','沈知韫停下脚步。','沈知韫主动按住自己的手腕。']:
        assert not any(r['kind'] in ('touch','stop') for r in rows(text)),text
        assert not remember(st,text)
    assert not remember(st,'你担心我失约了。',h)
    assert not remember(st,'你在报价上没有失约。',h)
    assert not remember(st,'你需要独处。',h)
    for text in ['徐念薇主动牵住我的手。','徐念薇主动吻了徐志北的唇。','徐念薇主动把手腕贴到徐志北的掌心。']:
        fx=rows(text,room=[x])
        assert len(fx)==1 and fx[0]['initiator']==x and fx[0]['kind']=='touch',(text,fx)
    remember(st,'停一下。',h)
    fx=rows('我轻吻沈知韫的脚踝。')
    sp._player_pause_facts('我想重新牵手。',[h],fx,st)
    assert fx[0]['result']=='blocked' and all(r['kind']!='resume_offer' for r in fx)
    assert '接触' in remember(st,'你说可以重新牵手了。',h)['pending']
    assert not remember(st,'我愿意重新接触。',h)
    print('R16 everyday gestures, reciprocal actions and ownership of pause PASS')
    for who,where,day,start,end in [(x,'工作室','周三','21:49','21:50'),(u,'徐家主宅','周日','14:49','14:50'),(u,'徐家主宅','周五','20:19','20:20')]:
        st = base()
        st['intimate']['present_actors']=[who]
        st['presence'][who]['location']=st['presence']['徐志北']['location']=where
        st['runtime']['weekday']=day
        for time,near in [(start,False),(end,True)]:
            st['runtime']['clock']=dict(day=1,time=time)
            plan=view(st,who)
            assert ('行程将尽' in plan['hint'])==near,(day,time,plan,ir.view(store)['weekday'])
    print('R17 weekday studio and weekend or evening visit cutoffs PASS')
    def message(text,kind='narration',who=''):
        return [dict(kind=kind,speaker=who,text=text)]
    for text,ok in [('徐志北当面揭穿了苏婉青的眼线身份。',True),('徐志北没有当面揭穿苏婉青的眼线身份。',False),('苏婉青喝了一口茶。',False)]:
        assert sp._su_exposure(message(text),text)==ok,text
    assert not sp._painting_clue(message('徐念薇扶住画框。'))
    assert not sp._painting_clue(message('徐念薇没有揭开旧画。'))
    assert sp._painting_clue(message('徐念薇揭开了那幅旧画。'))
    st=base()
    st['presence'][u]['location']='徐家主宅'
    st['intimate']['present_actors']=[u]
    st['mechanics']['secrets_unlocked']=['INTEL-002']
    st['panels']['系统宿主']['商业嗅觉']=100
    remember(st,'我决定替你掩护，不再给徐承邺报告。',u,u)
    save(st)
    world=ir.view(store)
    assert world['intel']['su_defection_confirmed'] and not world['intel']['pr_suppress_breaks_lock']
    world.update(npc_mind=st['npc_mind'],mechanics=st['mechanics'])
    assert '已明确决定替志北掩护' in sc.compile_state_qualitative_brief(world,root=root)
    print('R18 exposure, visible clues, cover and PR client contract PASS')
    for requested, stopped, expected in [(False,False,False),(True,True,False),(True,False,True)]:
        st=base()
        st['panels'][h].update(好感=90,堕落=30,体力=85,羞耻=55)
        save(st)
        fx=rows('我轻吻沈知韫的脚踝。')
        if requested:
            fx+=rows('请吻我。',h)
        if stopped:
            fx+=rows('停一下。',h)
        groups=dict(affection_events={},shame_events={h:[engine._event_tag('SHAME_01')]},
                    ds_events={h:[engine._event_tag('DS_17')]},depravity_events={})
        initiators=sp._gate_relations(engine,groups,fx,st,'C',True,[])
        out=engine.apply_story_events(groups,None,2,active_cast=[h],action_category='C',privacy=private,
                                      physiology_map={},defer_task=True,initiated=initiators)
        assert (h in out['consensual_chars'])==expected,(requested,stopped,initiators,out)
    print('R21 bodily response alone cannot establish consent PASS')
    st=base()
    st['panels']['系统宿主']['商业嗅觉']=100
    st['mechanics']['secrets_unlocked']=['INTEL-002']
    st['intel'].update(consumed=['INTEL-002'],su_defection_confirmed=True)
    proof=dict(kind='narration',speaker='',text='沈知韫出示原件，志北核对原始流水，深圳分部流水存在异常。')
    sp._record_opportunities(st,deepcopy(st),dict(input='核实材料',messages=[proof]),[h],1,2,[],[])
    assert 'INTEL-001' in st['mechanics']['host_opportunities']['intel']
    save(st)
    for key in ('acquire','arm','disarm'):
        req=dict(request_id='su-cover-'+key, base_revision=rr._revision(store._files()),save_epoch='epoch',intel_id='INTEL-001')
        fn=sp.acquire_intel if key=='acquire' else sp.toggle_business_leverage
        if key!='acquire':
            req['action']=key
        assert not fn(svc,req)['replayed'] and fn(svc,req)['replayed']
        intel=ss.load_bundle(root)[0]['intel']
        assert ss.su_cover_confirmed(intel) and intel['leverage_armed']==('INTEL-001' if key=='arm' else '')
    print('R22 unrelated intel acquisition and leverage preserve cover PASS')


def check_energy(root, *, pace=False, callback=None):
    import hashlib
    def undo_id(key):return hashlib.sha256(key.encode()).hexdigest()[:32]
    from types import SimpleNamespace
    from copy import deepcopy
    import injection_core as ic
    import interaction_runtime as ir
    import round_runtime as rr
    import save_store as ss
    import story_progression as sp
    import 存档清理器 as cleaner
    store = rr.RoundStore(root)
    assert root == Path.cwd() == store.root == cleaner.DEFAULT_ROOT and root in store.runtime.parents
    h, other = '沈知韫','徐念薇'
    decision = dict(prompt='接下来怎么做',options=[dict(id=k,text=v) for k,v in zip('ABC',['坐下','倒茶','我吮吸沈知韫的脚踝。'])])
    def read():
        return ss.load_bundle(root)[0]
    def seed(sta=144,vigor=90,active=False,energy=60,spent=0,phase='ready',clock='12:05',day=1,skills=(),laws=True):
        st = ss.default_state()
        st['panels']['系统宿主']['体力']=sta
        st['panels'][h]['体力']=energy
        st['runtime'].update(item_recovered=spent,phase=phase,clock=dict(day=day,time=clock) if clock else None)
        st['mechanics']['host_skills']=list(skills)
        st['intimate'].update(present_actors=[h],room_confirmed=True,scene_active=active,session_beats=int(active))
        st['intimate']['host_phys']['vigor']=vigor
        effects=['host_stamina:20','host_stamina:10']
        if laws:
            effects+=['host_cap:stamina:35:第一件增容','host_cap:stamina:20:第二件增容','host_endure:L2:二级续航']
        st['items']['active']=[ss.normalize_item_dict(dict(id=f'ITEM-{i:03d}',name=name,quantity=2 if i<=2 else 1,
            system_effect=eff,giftable=False)) for i,(name,eff) in enumerate(zip(['咖啡','糖','晨星','夜雨','续航'],effects),1)]
        st['items']['next_seq']=6
        recent=ss.load_bundle(root)[2] if (root/ss.SAVE_STATE_PATH).exists() else ss.default_recent()
        data=json.loads(store._files()['data.json'] or b'{}')
        data.pop('story_runtime',None)
        rr._atomic(root/'data.json',rr._json(data))
        ss.save_bundle(root,st,ss.default_memory_store(prologue_active=False),recent,data_dict=data)
        actual=sp.state(root,store._files())
        assert (actual['phase'],actual['item_recovered'],actual['clock'])==(phase,spent,st['runtime']['clock'])
        return st
    def reject(fn,reason):
        try:fn()
        except rr.RoundError as exc:
            assert reason in str(exc),str(exc)
            return
        raise AssertionError(reason)
    def tasks():
        path=root/sp.TASKS
        return json.loads(path.read_text()) if path.exists() else {'jobs':{},'latest':''}
    svc=SimpleNamespace(store=store,root=root,start=lambda:None,_expire=lambda t:None,_model_key=lambda b:None,
        _save_epoch=lambda:'epoch',_read=tasks,_public=lambda j:j,_blob=lambda k,s:store.runtime/(k+s),
        _stage_pending_undo=lambda key,**kwargs:cleaner.stage_undo_snapshot(root,undo_id(key),**kwargs),
        _promote_pending_undo=lambda key:cleaner.promote_undo_snapshot(root,undo_id(key)))
    def select(option='CUSTOM'):
        row=ir.segment(root,store._files())
        if row:
            store._write_playback(dict(version=1,segment_id=row['id'],revealed=len(row['messages']),completed=True))
        return dict(segment_id=row['id'] if row else '',option_id=option)
    def bill():return json.loads(store._files()['data.json'])['last_settlement']
    def local(key,text):
        sel=select()
        req=dict(request_id=key,action=text,selection=sel,base_revision=rr._revision(store._files()),save_epoch='epoch',entry_mode=ir.MODE)
        job=sp.create(svc,req)['task']
        assert job['status']=='committed',job.get('error')
        files=store._files()
        assert sp.create(svc,req)['task']['status']=='committed' and files==store._files()
        return bill()
    def submit(key,option='CUSTOM',cat='A',text='我坐下。',msg='徐志北坐了下来。',clock='12:05',day=1,sleep='none',start=None,events=(),fail=False,scene=None,lines=None):
        sel=select(option)
        files=store._files()
        ir.selection(root,files,sel,text)
        cost=sp.quote(root,files,sel,text)
        job=dict(request_id=key,action=text,selection=sel)
        ts=tasks()
        held=sp.reserve(svc,ts,job,files,cost)
        assert sp.stamina(root,held)==cost['before']-cost['total']
        job['status']='validating'
        sp.commit_tasks(store,held,ts)
        cond=dict(intensity=cat,effective_progress=False,scene=read()['presence']['徐志北']['location'] if pace else '徐家主宅',npc='徐念薇' if pace else h,action_changed=True,stress_signals=0,breakout_triggered=[])
        res=dict(category=cat,basis='依照现场行动',clock=dict(day=day,time=clock,basis='依照当前时刻'),events=list(events),
                 memory=dict(fact=msg),conditions=cond if cat!='SYSTEM' else None,sleep=dict(kind=sleep,start=start,evidence=msg if sleep!='none' else ''),task=None,items=[],scene_state=scene)
        req=dict(schema_version=3,entry_mode=ir.MODE,request_id=key,base_revision=job['working_revision'],input=text,
            messages=lines or [dict(kind='narration',speaker='',text=msg)],operation=None,handoff='',decision=decision,selection=sel,resolution=res,
            audit=dict(required_reads_verified=True,origin='player_action',reservation=deepcopy(job['reservation'])))
        if fail:
            reject(lambda:store.submit(req),fail)
            sp.refund(svc,ts,job,'failed','校验失败')
            assert store._files()==files and job['refund']['amount']==cost['total']
            return
        store.submit(req)
        assert rr.RoundStore(root).submit(req)['replayed']
        return bill()
    if callback:
        return callback(root,store,seed,submit,local,read)
    if pace:
        return check_pace(root,store,seed,submit,local,read)
    seed(clock=None)
    submit('energy-start','BEGIN','SYSTEM','继续当前剧情')
    st=seed()
    files=store._files()
    prof=sp.host_stamina_profile(root,files)
    assert (prof['stamina_max'],prof['endure_level'])==(155,2),prof
    assert ss.parse_host_cap_effect('host_cap:stamina:55')[0]==50
    q=sp.item_quote(root,files,'ITEM-001',2)
    assert (q['quantity'],q['recovery'],q['overflow'],q['remaining_budget'])==(1,11,9,89),q
    print('E01 stacked cap, single-item ceiling and partial coffee PASS',flush=True)
    reject(lambda:sp.item_quote(root,files,'ITEM-001',3),'库存不足')
    reject(lambda:sp.item_quote(root,files,'ITEM-001',6),'1至5')
    reject(lambda:sp.item_quote(root,files,'ITEM-005'),'未登记')
    assert store._files()==files
    r=local('coffee','使用恢复道具 ITEM-001 ×2')
    assert (r['stamina_before'],r['stamina_after'],r['item_budget'],r['vigor_after'])==(144,155,89,100),r
    assert read()['items']['active'][0]['quantity']==1 and read()['runtime']['action_index']==0
    reject(lambda:sp.item_quote(root,store._files(),'ITEM-001'),'已满')
    assert read()['items']['active'][0]['quantity']==1
    print('E02 inventory, local commit, overflow, replay and full refusal PASS',flush=True)
    cleaner.restore_latest_undo(root,request_id='undo-coffee')
    st=read()
    assert (st['panels']['系统宿主']['体力'],st['intimate']['host_phys']['vigor'],st['runtime']['item_recovered'],st['items']['active'][0]['quantity'])==(144,90,0,2)
    print('E03 undo restores both pools, allowance and stock PASS',flush=True)
    seed()
    r=submit('fixed','B','B','倒茶')
    assert (r['reserved'],r['net_cost'],r['stamina_after'],r['intimate_discount'],r['endure_level'])==(4,4,140,False,2),r
    r=submit('custom')
    assert (r['reserved'],r['refunded'],r['net_cost'],r['stamina_after'])==(7,6,1,139),r
    submit('bad-tier','B','C','倒茶',fail='重新定价')
    print('E04 fixed B, custom refund, failed settlement recovery PASS',flush=True)
    for vigor,cost in [(14,2),(15,1)]:
        seed(11,vigor,True)
        w=ir.view(store)['progression']
        assert w['continuation'] and w['vigor_costs']==dict(A=1,B=2,C=4)
        r=submit('floor'+str(vigor),'C','C',decision['options'][2]['text'],msg=decision['options'][2]['text'],scene=dict(present_actors=[h],intimate_active=True))
        assert (r['reserved'],r['net_cost'],r['stamina_after'],r['vigor_after'])==(cost,cost,11-cost,vigor-4),r
        assert not sp.stamina_guard_info(root,store._files())['active']
    print('E05 continuation C, vigor 14/15 and next guard PASS',flush=True)
    seed(0,13,True,phase='resting',spent=80)
    for text in ['停一下。','（到此为止）','停手！','别继续','结束互动']:
        assert sp.quote(root,store._files(),select(),text)['kind']=='pause'
    for text in ['停一下，然后去公司。','我先喝茶。','不要停。']:
        reject(lambda:sp.quote(root,store._files(),select(),text),'体力不足')
    r=local('zero-stop','停一下。')
    st=read()
    assert r['net_cost']==0 and r['vigor_after']==13 and not st['intimate']['scene_active'] and not st['intimate']['session_beats']
    assert '玩家暂停' in st['npc_mind'][h]['relations']['pending'] and st['runtime']['phase']=='resting'
    r=local('zero-mint','使用恢复道具 ITEM-002 ×2')
    assert r['stamina_after']==20 and r['item_budget']==0 and r['phase']=='ready' and r['vigor_after']==48,r
    reject(lambda:sp.item_quote(root,store._files(),'ITEM-001'),'额度')
    print('E06 zero-balance stop, replay, recovery and budget exhaustion PASS',flush=True)
    # Each entry must carry actual evidence through the same settlement gate.
    seed()
    submit('energy-choice-reset')
    heavy=decision['options'][2]['text']
    compact='（向沈知韫提议吮吸她的脚踝）'
    for n in (0,14,15,16,34,35):
        seed(energy=n)
        opts=ir.view(store)['relation_options'][h]['options']
        assert ('rest' in {x['id'] for x in opts})==(n<35),(n,opts)
        for i,(option,text) in enumerate([('CUSTOM',heavy),('CUSTOM','（强行继续吮吸沈知韫的脚踝）'),('CUSTOM',compact),('C',heavy),('CUSTOM','我等她回答。')]):
            sel=select(option)
            fs=store._files()
            ir.selection(root,fs,sel,text)
            tags=[dict(group='shame_events',target=h,tags=[ic._event_tag('SHAME_03')],evidence=heavy[:-1])] if i==4 else []
            try:
                q=sp.quote(root,fs,sel,text)
                res=dict(category='C',basis='按正文实况',clock=dict(day=1,time='12:05',basis='同一时刻'),events=tags,memory=dict(fact=heavy),
                    sleep=dict(kind='none',start=None,evidence=''),task=None,items=[],scene_state=dict(present_actors=[h]),
                    conditions=dict(intensity='C',effective_progress=False,scene='徐家主宅',npc=h,action_changed=True,stress_signals=0,breakout_triggered=[]))
                body=dict(input=text,selection=sel,resolution=res,operation=None,messages=[dict(kind='narration',speaker='',text=heavy)],audit=dict(reservation=dict(status='held',quote=q)))
                out=sp.resolution(root,fs,body)
            except rr.RoundError as exc:
                assert n<=15 and '负荷' in str(exc),(n,i,str(exc))
            else:
                assert n>15 and any(f.get('rank')==3 for f in out['facts']),(n,i)
                if tags: assert out['events']['shame_events'][h]==tags[0]['tags']
            assert store._files()==fs
    print('E07 six stamina levels by five entry paths PASS',flush=True)
    seed(energy=15)
    submit('denied','CUSTOM','C',msg=heavy,fail='负荷')
    r=submit('neg','CUSTOM','A','我没有吮吸沈知韫的脚踝。','我没有吮吸沈知韫的脚踝。')
    assert read()['panels'][h]['体力']==15
    seed(energy=0)
    submit('zero-light',cat='C',msg='我轻吻沈知韫的脚踝。',fail='无负荷')
    st=read();st['presence'][other]['location']='徐家主宅';st['panels'][other]['体力']=12
    st['intimate']['present_actors']=[h,other]
    ss.save_bundle(root,st,ss.load_bundle(root)[1])
    submit('care',text='递水。',msg='我递给沈知韫温水。沈知韫接过水喝了一口。',scene=dict(present_actors=[h,other]))
    st=read()
    assert (st['panels'][h]['体力'],st['panels'][other]['体力'])==(5,12),st['panels']
    print('E08 no-load, negation, room-specific care and rejected prose refund PASS',flush=True)
    seed(10,45,spent=17,clock='23:58')
    r=submit('midnight',clock='00:02',day=2)
    assert (r['stamina_after'],r['item_budget'],r['closed_round'])==(13,83,1),r
    r=submit('night','REST','SYSTEM','继续休息','从凌晨零点十分睡到早上七点。','07:00',2,'overnight',dict(day=2,time='00:10'))
    assert (r['stamina_after'],r['vigor_after'],r['item_budget'],r['closed_round'])==(155,100,100,None),r
    print('E09 clock tick, midnight and single overnight reset PASS',flush=True)
    seed(0,20,True,spent=7,phase='resting',skills=['vitality_pacing'])
    r=submit('short','REST','SYSTEM','继续休息','坐下歇了片刻。','12:20',sleep='interrupted')
    assert r['stamina_after']==0 and r['phase']=='resting' and r['item_budget']==93 and not read()['intimate']['scene_active'],r
    r=submit('longer','REST','SYSTEM','继续休息','在沙发上休息了半小时。','12:50',sleep='interrupted')
    assert r['stamina_after']==15 and r['phase']=='ready' and r['item_budget']==93,r
    seed(0,10,phase='resting',clock='12:50')
    r=submit('tick','REST','SYSTEM','继续休息','一直休息到一点。','13:00',sleep='interrupted')
    assert r['stamina_after']==4 and r['phase']=='ready',r
    print('E10 short rest, skill and base recovery out of exhaustion PASS',flush=True)
    seed(energy=20)
    def tagged(key,text,eid,clock):
        return submit(key,msg=text,clock=clock,events=[dict(group='ds_events',target=h,tags=[ic._event_tag(eid)],evidence=text[:-1])])
    tagged('nap1','沈知韫午睡了三十分钟。','DS_12','12:35')
    assert read()['panels'][h]['体力']==35,read()['panels'][h]
    tagged('nap2','沈知韫午睡了三十分钟。','DS_12','13:05')
    assert read()['panels'][h]['体力']==35
    tagged('awake1','沈知韫失眠了。','DS_09','13:10')
    left=read()['panels'][h]['体力']
    tagged('awake2','沈知韫失眠了。','DS_09','13:15')
    assert read()['panels'][h]['体力']==left<35
    submit('sleepless','REST','SYSTEM','继续休息','徐志北从夜里十一点睡到了早晨。','07:00',2,'overnight',dict(day=1,time='23:00'))
    assert read()['panels'][h]['体力']==left and not read()['mechanics']['insomnia_applied'][h]
    print('E11 daily nap and insomnia limits PASS',flush=True)
    seed(144)
    def tx(key,item,fn):
        select()
        req=dict(request_id=key,base_revision=rr._revision(store._files()),save_epoch='epoch',item_id=item)
        result=fn(svc,req)
        assert not result['replayed'] and fn(svc,req)['replayed']
        return result['receipt']
    r=tx('unload','ITEM-003',sp.discard_item)
    assert r['stamina_after']==r['stamina_max_after']==120,r
    st=read();st['panels']['系统宿主']['积分']=900
    st['shop']['dynamic_catalog']=[dict(sp.load_shop_catalog(root)['items'][0],id='DYN-101',name='合成法则',type='永久性',grade='T2',
        usage_mode=ss.infer_usage_mode('host_cap:stamina:10:增加容量',False),system_effect='host_cap:stamina:10:增加容量')]
    ss.save_bundle(root,st,ss.load_bundle(root)[1])
    r=tx('expand','DYN-101',sp.redeem_shop_item)
    assert r['cap_gain']==10 and r['stamina_gain']==0 and sp.stamina(root,store._files())==120,r
    print('E12 cap loss clamps, purchase adds capacity only and replays PASS',flush=True)
    seed(7,14,active=False)
    r=submit('exhausted-custom')
    assert r['phase']=='ready' and r['stamina_after']==6 and r['refunded']==6,r
    seed(1,14,active=False)
    r=submit('one','A','A','坐下')
    assert r['stamina_after']==0 and r['phase']=='resting',r
    seed(1,14,laws=False)
    reject(lambda:sp.quote(root,store._files(),dict(option_id='A'),'坐下'),'体力不足')
    print('E13 zero during hold and one-point A threshold PASS',flush=True)
    seed(energy=14)
    labor='沈知韫搬起了沉重的画框。'
    submit('heavy-work',msg=labor,fail='高负荷劳动')
    handover='徐志北从沈知韫手中接过了画框。'
    r=tagged('take-over',handover,'DS_09','12:06')
    assert read()['panels'][h]['体力']==14 and not r['events']['ds_events'].get(h)
    seed(energy=40)
    submit('labor',cat='B',msg=labor,events=[dict(group='ds_events',target=h,tags=[ic._event_tag('DS_09')],evidence=labor[:-1])])
    assert read()['panels'][h]['体力']==36,read()['panels'][h]
    print('E14 delegated labor and single scaled charge PASS',flush=True)
    costs=sp.config(root)['resource']['vigor_costs']
    for charm,skill,drain in [(67,False,12),(70,False,12),(75,False,12),(85,False,12),(95,False,12),(95,True,10)]:
        st=ss.default_state();st['panels']['系统宿主']['魅力']=charm
        st['mechanics']['host_skills']=['vitality_pacing'] if skill else []
        st['intimate'].update(scene_active=True,present_actors=[h])
        hp=st['intimate']['host_phys'];hp.update(desire=85,climax=80)
        for turn in (1,2):
            prev=hp['vigor']
            ic.advance_intimate_state(st,{},active_cast=[h],scene_state=dict(host_release=True),category='C',
                prose_text='我进入沈知韫的体内并射出。',vigor_costs=costs)
            assert prev-hp['vigor']==7+drain+(3 if turn==2 and not skill else 0),(charm,hp)
            assert hp['release_count']==hp['session_releases']==turn and hp['desire']==20 and hp['climax']==hp['edging_streak']==0
            assert hp['refractory']==(1 if skill else turn)
        ic.advance_intimate_state(st,{},active_cast=[h],category='A',sleep_kind='overnight')
        assert hp['release_count']==2 and hp['session_releases']==0 and hp['vigor']==100 and hp['refractory']==0
    st=ss.default_state();st['buffs']['host']=[dict(domain='mental',turns=1)]
    assert ic.vigor_loads(st,costs,[h])==dict(A=1,B=3,C=6)
    print('E15 charm, pacing, focus, release and recovery PASS',flush=True)
    seed(65,80,True)
    st=read();st['intimate']['host_phys'].update(desire=85,climax=81,edging_streak=1)
    ss.save_bundle(root,st,ss.load_bundle(root)[1])
    for i in range(2):
        r=submit('hold'+str(i),cat='C',text='保持临界，先不射。',msg='我进入沈知韫的体内。',scene=dict(host_release=True,intimate_active=True,present_actors=[h]))
        hp=read()['intimate']['host_phys']
        assert hp['release_count']==0 and hp['edging_streak']==2+i and not any(r['intimate_meta']['economy_bonus'].values()),hp
        assert (hp['climax'],hp['vigor'])==[(87,76),(93,70)][i],hp
    r=local('stop-after-hold','（到此为止）')
    assert r['vigor_after']==70 and read()['intimate']['host_phys']['edging_streak']==0
    print('E16 held edge, no unchosen release or repeat reward, pause PASS',flush=True)
    seed(11,15,False)
    r=submit('entry',cat='C',msg=heavy,scene=dict(present_actors=[h],intimate_active=True))
    assert (r['reserved'],r['refunded'],r['net_cost'],r['stamina_after'])==(7,6,1,10) and not r['intimate_discount'],r
    seed(energy=25)
    tagged('no-nap','沈知韫午睡了片刻。','DS_12','12:15')
    tagged('no-sleep','沈知韫坐下了。','DS_13','12:16')
    assert read()['panels'][h]['体力']==25
    print('E17 first beat guard, short nap and unsupported sleep PASS',flush=True)
    seed(energy=18,spent=16,clock='22:40')
    for i,desc in enumerate(('徐志北一夜没睡。','徐志北没有睡着。','徐志北把文件看到了早晨。','沈知韫睡到早晨。')):
        submit('false-night'+str(i),'REST','SYSTEM','继续休息',desc,'07:00',2,'overnight',dict(day=1,time='23:00'),fail='实际休息')
    assert read()['runtime']['item_recovered']==16
    submit('false-break','REST','SYSTEM','继续休息','我打算休息半小时。','23:10',sleep='interrupted',fail='实际休息')
    msg='沈知韫安稳地睡了整夜。'
    r=submit('single-night',msg=msg,clock='07:00',day=2,events=[dict(group='ds_events',target=h,tags=[ic._event_tag(t) for t in ('DS_12','DS_13')],evidence=msg[:-1])])
    assert r['events']['ds_events'][h]==[ic._event_tag('DS_13')] and read()['panels'][h]['体力']==58,r['events']
    seed(energy=16)
    tagged('no-real-nap','沈知韫没有午睡。','DS_12','12:40')
    tagged('other-nap','徐志北午睡了半小时。','DS_12','13:10')
    assert read()['panels'][h]['体力']==16
    print('E18 negated, misattributed and overlapping sleep evidence PASS',flush=True)
    seed(energy=14)
    for i,desc in enumerate(('徐志北搬起了画框。','沈知韫没有搬起画框。','徐志北替沈知韫搬起了画框。')):
        tagged('work-other'+str(i),desc,'DS_09','12:07')
        assert read()['panels'][h]['体力']==14
    st=read();st['intimate'].update(present_actors=[],room_confirmed=True)
    ss.save_bundle(root,st,ss.load_bundle(root)[1])
    sp.check_proposal(root,store._files(),heavy)
    assert sp.physical_work(ic,'沈知韫搬起画框，徐志北从沈知韫手中接过了画框。',[h])==({h},set())
    print('E19 exertion owner, completed work and empty room PASS',flush=True)
    for initial in (95,144,155):
        seed(sta=initial)
        notes=[]
        host=ic.process_host_system([ic._event_tag('HOST_03')],{h:[ic._event_tag('SHAME_07')]},root/rr.FILES[0],stamina_max=155,calc_notes_out=notes)
        actual=min(30,155-initial)
        assert host['体力']==initial+actual and sum(f'肾上腺素回体 +{actual}，溢出 {30-actual}' in note['text'] for note in notes)==1,(host,notes)
    print('E20 single adrenaline grant, headroom and overflow PASS',flush=True)
    for lv in (1,2,3):
        st=seed(sta=5,vigor=10,skills=['vitality_pacing'])
        st['items']['active'][-1]['system_effect']=f'host_endure:L{lv}:合成续航'
        ss.save_bundle(root,st,ss.load_bundle(root)[1])
        prof=sp.cost_profile(root,store._files())
        assert prof['endure_level']==lv and prof['costs']==dict(A=1,B=4,C=6 if lv==3 else 7),prof
        r=submit('recover-level'+str(lv),'REST','SYSTEM','继续休息','我休息了一小时。','13:05',sleep='interrupted')
        assert (r['stamina_after'],r['vigor_after'])==((36,26) if lv==3 else (26,22)),(lv,r['stamina_after'],r['vigor_after'])
    print('E21 endurance tiers, pacing and both pools PASS',flush=True)


def check_pace(root,store,seed,submit,local,read):
    from copy import deepcopy
    import save_store as ss
    import interaction_runtime as ir
    import round_runtime as rr
    import story_progression as sp
    ic=rr._engine(root,root)
    h,b='徐念薇','沈知韫'
    private='locked_private'
    def start(active=False):
        st=seed(sta=100,vigor=100,energy=100,laws=False)
        st['items']=ss.default_state()['items']
        for who in ('徐志北',h):
            st['presence'][who].update(location='工作室',reason='试挂画稿')
        st['intimate'].update(present_actors=[h],room_confirmed=True,privacy=private,
                              scene_active=active,session_beats=int(active),session_participants=[h] if active else [])
        return st
    def save(st):
        ss.save_bundle(root,st,ss.load_bundle(root)[1])
    def opts():return {o['id']:o['snippet'] for o in ir.view(store)['relation_options'][h]['options']}
    def show(label):
        s=read();i=s['intimate'];hp=i['host_phys'];p=s['panels'][h]
        row=(s['panels']['系统宿主']['体力'],hp['vigor'],hp['desire'],hp['climax'],p['体力'],p['欲望'],p['高潮'],i['wetness'][h],p['好感'])
        print(label,row,list(opts()),flush=True)
        return row
    def beat(key,text,msg,cat='A',ids=(),scene=None):
        ev=[dict(group='ds_events',target=h,tags=[ic._event_tag(t) for t in ids],evidence=msg.rstrip('。'))] if ids else []
        return submit('pace-'+key,text=text,msg=msg,cat=cat,events=ev,scene=scene)
    seed(clock=None);submit("pace-start","BEGIN","SYSTEM","继续当前剧情")
    save(start());show('studio-start')
    beat('hang',opts()['hang'],'徐念薇和我一起核对完画稿。她把铅笔搁在画框左角。')
    show('studio-shared');common=store._files();choices=opts();routes={}
    assert {'support','adjust','rest_art'}<=choices.keys(),choices
    for line in ('徐念薇抽回手。','徐念薇把承重的手抽回，说停。','徐念薇说停。'):
        rows=ic._prose_facts(line+'徐念薇主动牵起我的手。',[h])
        assert rows[-1]['result']=='blocked',rows
    for key,msg in [('support','我接过支架。徐念薇把原本承重的手抽回，又主动牵起我的手，把支点往左移了半寸。'),
                    ('adjust','我轻吻徐念薇的手腕。她点了点右边的刻度，我把支点挪到那里。'),
                    ('rest_art','我们放下画框，两个人各自坐下休息。')]:
        if key!='support':
            store._commit_files(common)
        active=key!='rest_art'
        r=beat(key,choices[key],msg,'C' if active else 'A',['DS_04','DS_14'] if active else [],dict(present_actors=[h],intimate_active=active))
        routes[key]=show(key)
        assert read()['intimate']['scene_active']==active
        assert ('finish' in opts())==active
        assert r['intimate_meta']['pace']=={'support':'active','adjust':'maintain','rest_art':'idle'}[key]
        if active:
            fx=ic._prose_facts(msg,[h]);assert len(fx)==1 and fx[0]['occurred'] and fx[0]['initiator']==(h if key=='support' else '徐志北'),fx
            for ctrl in (-30,0,20):
                st=read();st['intimate']['control'][h]=ctrl;save(st)
                options=ir.view(store)['relation_options'][h]['options']
                assert len(options)==len(opts()) and ('invite_lead' in opts())==(ctrl==0)
    assert routes['support'][4]>routes['adjust'][4] and routes['adjust'][1]<routes['rest_art'][1]
    print('P01 same low-level studio starting point, three editable proposals PASS',flush=True)
    def plain(who=h,room=None):
        st=ss.default_state();room=room or [who]
        st['intimate'].update(privacy=private,present_actors=room,room_confirmed=True,scene_active=True,session_beats=1,session_participants=[who])
        return st
    for who in ss.HEROINES:
        for level in range(4):
            for mode,hits in [('idle',()),('single',(2,)),('repeat',(2,3,4)),('stop',(2,3))]:
                st=plain(who);it=st['intimate'];it['wetness'][who]=20;st['panels'][who].update(欲望=60,被动=4)
                if level:st['buffs']['actors'][who]=[dict(name='合成',domain='sensual',tier=f'L{level}',turns=5)]
                curve=[]
                for n in range(1,6):
                    text=f'我轻吻{who}的手腕。' if n in hits else '我们看着窗外。'
                    if mode=='stop' and n==4:text=f'{who}说停。我轻吻{who}的手腕。'
                    old=it['wetness'][who]
                    result=ic.advance_intimate_state(st,{},active_cast=[who],category='C' if n in hits or '说停' in text else 'A',prose_text=text,scene_state=dict(intimate_active=True))
                    w=it['wetness'][who];curve.append(w)
                    if n in hits:assert w>old or w==100
                    else:assert w==max(0,old-(10 if level>=2 else 15)) and not it['scene_active'],(who,level,mode,curve)
                    assert not it['traces'][who] and it['attire'][who]['state']=='neat'
                if who=='沈知韫' and level in (0,2):
                    assert curve=={'idle':([5,0,0,0,0],[10,0,0,0,0]),'single':([5,24,9,0,0],[10,39,29,19,9]),'repeat':([5,24,43,62,47],[10,39,68,97,87]),'stop':([5,24,43,28,13],[10,39,68,58,48])}[mode][level//2],(who,curve)
                elif who=='徐念薇' and level in (0,2):
                    assert curve=={'idle':([5,0,0,0,0],[10,0,0,0,0]),'single':([5,29,14,0,0],[10,44,34,24,14]),'repeat':([5,29,53,77,62],[10,44,78,100,90]),'stop':([5,29,53,38,23],[10,44,78,68,58])}[mode][level//2],(who,curve)
                print(who,level,mode,curve)
    print('P02 local curves, four inputs, four tiers, three people PASS',flush=True)
    for key in ('normal','maintain'):
        st=start(True);it=st['intimate'];it['host_phys'].update(desire=82,climax=30);st['panels'][h]['欲望']=60;save(st)
        beat(key,'继续配合' if key=='normal' else '保持此刻','我进入徐念薇的体内。','C',['DS_04','DS_16'])
        row=show(key)
        if key=='normal':normal=row
        else:
            assert row[:2]==normal[:2] and row[4]==normal[4]<100 and row[1]<100
            assert row[3]-30==(normal[3]-30)//2>0 and row[6]==normal[6]//2>0,(normal,row)
    assert ic._compute_orgasm_mult(100,100,host_charm=100,host_desire=100,edging_streak=5,session_orgasms=3,acute_shame=90,creampie_count=8,raw_org_add=30)[0]==1.50
    print('P03 matched costs, halved gains and multiplier limit PASS',flush=True)
    for source in ('base','buff','aura'):
        st=start(True);i=st['intimate'];i['wetness'][h]=80;st['panels'][h].update(欲望=60,高潮=40,好感=80,羞耻=35)
        if source=='aura':
            item=next(it for it in json.loads((root/'txt文件/系统商城目录.json').read_text())['items'] if it.get('system_effect','').startswith('aura:反差礼装:L2'))
            st['items']['delivered']=[ss.normalize_item_dict(dict(item,id='ITEM-001',target=h,status='已交付'))]
            st=ss.normalize_state(st);ic.equip_wardrobe_item(st,h,st['intimate']['wardrobe'][h]['owned'][0]['id'])
            assert ic.collect_passive_aura_map(st,active_cast=[h])[0][h]==2
        if source=='buff':st['buffs']['actors'][h]=[dict(name='合成官能',domain='sensual',tier='L2',turns=2)]
        save(st)
        for n in (1,2):
            beat(source+str(n),'看画稿','我询问徐念薇画框的尺寸。')
            row=show(source+str(n));assert row[5:8]==(60-5*n,40-15*n,80-n*(15 if source=='base' else 10)),row
            assert not read()['intimate']['scene_active'] and not read()['intimate']['traces'][h]
        if source=='buff':assert not read()['buffs']['actors'][h]
    print('P04 full settlement without equipment, timed buff and equipped aura PASS',flush=True)
    for key,tail in [('size','我询问徐念薇画框的尺寸。'),('yes','我递给徐念薇毯子。徐念薇接过毯子。'),('no','我递给徐念薇毯子。徐念薇婉拒了毯子。')]:
        st=start(True);i=st['intimate'];i['afterglow_window'][h].update(turns=2,orgasm_count=1,fluid_relief_grace=True)
        st['panels'][h]['体力']=60;st['npc_mind'][h]['resentment']=15;save(st)
        assert 'blanket' in opts()
        r=beat(key,'问尺寸' if key=='size' else opts()['blanket'],tail)
        row=show(key);it=read()['intimate'];yes=key=='yes';meta=r['intimate_meta']
        assert (row[4],row[8],it['afterglow_window'][h]['turns'],read()['npc_mind'][h]['resentment'])==((66,31,2,5) if yes else (62,30,1,15)),meta
        assert meta['natural_recovery'][h]['effective']==2 and bool(meta['aftercare_triggered'])==yes
        if yes:
            beat('again','再递毯子',tail);assert show('again')[4:9:4]==(68,31) and read()['intimate']['afterglow_window'][h]['turns']==1
            beat('expire','稍等','我看着画稿。');assert show('expire')[4]==70 and 'blanket' not in opts()
    print('P05 natural rest, accepted once, refused care and expiry PASS',flush=True)
    def interrupted():
        st=start(True);i=st['intimate'];i['host_phys'].update(edging_streak=3,climax=95,desire=90);st['panels'][h].update(欲望=89,高潮=88)
        st['counters']['空耗_连续未纾解_'+h]=2;st['mechanics']['c_streak'][h].update(tier='C_轻度',count=2)
        st['director'].update(calm_streak=5,sensual_drought=4);save(st)
    def cleared():
        s=read();i=s['intimate'];assert not i['scene_active'] and not i['session_participants'] and not i['host_phys']['edging_streak']
        assert not s['counters']['空耗_连续未纾解_'+h] and not s['mechanics']['c_streak'][h]['count']
        assert not s['director']['calm_streak'] and not s['director']['sensual_drought'],s['director']
        assert s['panels'][h]['体力']==100 and i['host_phys']['vigor']==100
    interrupted();beat('call','听听动静','手机响了。我轻吻徐念薇的手腕。徐念薇攀上高潮。','C',['DS_04','DS_16','DS_17'])
    cleared();show('call');assert 'check_again' in opts() and not read()['intimate']['total_orgasms'][h]
    beat('check',opts()['check_again'],'我问徐念薇要不要继续。');show('check');assert 'check_again' not in opts() and not read()['intimate']['scene_active']
    interrupted();beat('enter','等一下','有人推门进来。我轻吻徐念薇的手腕。','C',['DS_04'],dict(privacy=private,intimate_active=True,present_actors=[h]))
    cleared();assert read()['intimate']['privacy']=='open_public' and 'check_again' not in opts()
    interrupted();beat('withdraw','听她说','电话响了。徐念薇说停。');cleared();assert 'check_again' not in opts()
    interrupted();local('pace-pause',opts()['finish']);cleared();assert 'check_again' not in opts() and show('pause')[0]==100
    for kw in [dict(location_changed=True),dict(sleep_kind='overnight'),dict(elapsed_hours=1),dict(active_cast=[]),dict(scene_state=dict(sub_location='走廊'))]:
        st=plain();st['intimate']['sub_location']='画室';ic.advance_intimate_state(st,{},prose_text='手机响了。',**kw)
        assert not st['intimate']['withdrawal_tracker'][h]['turns']
    print('P06 single invitation, entry, withdrawal, pause, sleep and departure PASS',flush=True)
    for msg in ['徐念薇没高潮。','徐念薇还没迎来高潮。','徐念薇几乎攀上高潮。','徐念薇说“我攀上高潮了”。','徐念薇看见沈知韫攀上高潮。','徐念薇绝顶聪明。','徐念薇快要高潮了。','徐念薇说停。徐念薇攀上高潮。']:
        assert not any(r['kind']=='peak' for r in ic._prose_facts(msg,[h,b])),msg
    for key,desc in [('peak','徐念薇攀上高潮。'),('solo','我进入徐念薇的体内并射出。'),('sync','我进入徐念薇的体内并射出。徐念薇攀上高潮。')]:
        st=start(True);it=st['intimate'];it['host_phys'].update(desire=90,climax=85);save(st)
        for n in range(2 if key=='sync' else 1):
            if n:
                st=read();st['intimate']['host_phys'].update(desire=90,climax=85);save(st)
            meta=beat(key+str(n),'保持临界',desc,'C',scene=dict(intimate_active=True,present_actors=[h]))['intimate_meta']
            it=read()['intimate'];show(key+str(n))
            assert it['total_orgasms'][h]==(n+1 if key!='solo' else 0) and it['host_phys']['release_count']==(n+1 if key!='peak' else 0),it['host_phys']
            assert meta['synced_climax']==(key=='sync'),meta
            assert bool(meta['economy_bonus']['pts'])==(key=='sync' and not n),meta
            if key=='sync':assert it['session_orgasms'][h]==it['host_phys']['session_releases']==n+1
    st=plain(room=[h,b]);it=st['intimate'];it['host_phys'].update(desire=90,climax=85)
    meta=ic.advance_intimate_state(st,dict(ds_events={b:[ic._event_tag('DS_17')]}),category='C',active_cast=[h,b],prose_text='我进入徐念薇的体内并射出。沈知韫攀上高潮。')
    assert not meta['synced_climax'] and not meta['economy_bonus']['pts']
    print('P07 actual peaks, same participant, no duplicate reward or unrelated sync PASS',flush=True)
    for where in ('ordinary','visible','hidden','covered','blind','offroom','nude'):
        st=start();i=st['intimate'];i['wetness'][h]=100;st['presence'][b]['location']='工作室'
        if where!='offroom':i['present_actors'].append(b)
        if where=='nude':i['attire'][h]['state']='nude'
        if where=='blind':st['buffs']['actors'][b]=[dict(name='眼罩',modifier='blindfold',domain='sensual',tier='L1',turns=1)]
        save(st)
        desc='徐念薇的裙摆洇湿了。'
        if where=='hidden':desc='徐念薇的内衣湿了。'
        if where=='covered':desc+='徐念薇用外套遮住水痕。'
        desc+='沈知韫看见徐念薇裙摆的水痕。' if where!='ordinary' else '我推开窗。'
        if where=='ordinary':desc='我推开窗。'
        r=beat('cloth-'+where,'等一下',desc,scene=dict(attire_updates={h:dict(state='wet')},trace_adds={h:[dict(kind='湿润水痕',desc='水痕',turns=5,visible=True)]}))
        it=read()['intimate'];ts=[t for t in it['traces'][h] if t['kind']=='湿润水痕'];ms=ss.load_bundle(root)[1]
        assert bool(ts)==(where not in ('ordinary','nude')),(where,ts)
        if ts:assert ts[0]['visible']==(where not in ('hidden','covered')) and ts[0]['turns']==3
        assert bool(r['intimate_meta']['cloth_seen'])==(where=='visible'),(where,r['intimate_meta'])
        assert not it['inter_heroine'][b+'->'+h]
        if where!='ordinary':assert (b in ms['pending_buffer']['known_by'])==(where=='visible'),(where,ms['pending_buffer'])
        if where=='visible':
            for k in [2,1,0]:
                beat('fade'+str(k),'看画稿','两个人翻看画稿。');it=read()['intimate']
                assert (it['attire'][h]['state']=='wet')==bool(k) and [t['turns'] for t in it['traces'][h] if t['kind']=='湿润水痕']==([k] if k else [])
    for line in ('徐念薇把水痕遮住。','徐念薇换下湿裙子。','徐念薇擦干了裙摆的水痕。'):
        st=plain();it=st['intimate']
        for msg in ('徐念薇的裙摆洇湿了。',line):
            ic.advance_intimate_state(st,{},active_cast=[h],prose_text=msg)
        ts=it['traces'][h]
        if '遮住' in line:assert len(ts)==1 and not ts[0]['visible'] and ts[0]['turns']==2
        else:assert not ts and it['attire'][h]['state']=='neat'
    print('P08 visible fabric, occlusion, explicit observer, distance, duration and memory PASS',flush=True)
    st=start(True);st['panels'][h]['欲望']=85;st['intimate']['host_phys'].update(climax=80,desire=88);save(st)
    for n in range(1,4):
        r=beat('streak'+str(n),'维持','我进入徐念薇的体内。','C',['DS_04','DS_11'])
        s=read();it=s['intimate'];show('streak'+str(n))
        assert s['counters']['空耗_连续未纾解_'+h]==min(n,2) and s['panels'][h]['体力']==100-2*n
        assert ic._event_tag('DS_11') not in r['events']['ds_events'][h]
        if n==2:control=it['control'][h]
        if n==3:assert it['control'][h]==control
    beat('stop-after','我先停下休息，喝杯水。','我先停下休息。徐念薇攀上高潮。','A')
    s=read();assert not s['counters']['空耗_连续未纾解_'+h] and not s['intimate']['total_orgasms'][h]
    assert s['panels'][h]['体力']==94 and not s['intimate']['scene_active']
    assert not ic.slow_beat('不再维持此刻') and ic.slow_beat('保持此刻')
    st=plain();it=st['intimate'];it['withdrawal_tracker'][h]=dict(armed=True,turns=1);it['scene_active']=False
    assert not ss.normalize_state(st)['intimate']['withdrawal_tracker'][h]['turns']
    assert not ic.pace_interruption(it,[h],'没有人进来，电话没响。')
    for msg in ['手机响了。我们就到这里。','电话响了。徐念薇离开了工作室。']:
        st=plain();ic.advance_intimate_state(st,{},active_cast=[h],prose_text=msg)
        assert not st['intimate']['withdrawal_tracker'][h]['turns']
    print('P09 short-lived counters, mixed pause and retired penalties PASS',flush=True)
    for n in (1,2):
        st=start(True);st['panels'][h]['体力']=60;st['intimate']['afterglow_window'][h].update(turns=2,orgasm_count=1);save(st)
        msg='我递给徐念薇毯子。徐念薇接过毯子。' if n==1 else '我询问徐念薇画框的尺寸。'
        submit('pace-overlap'+str(n),msg=msg,events=[dict(group='affection_events',target=h,tags=[ic._event_tag('AFFECTION_03')],evidence=msg[:-1])])
        assert read()['panels'][h]['好感']==(31 if n==1 else 30)
    for slow in (False,True):
        st=start(True);st['panels'][h].update(欲望=60,高潮=70);save(st)
        beat('cross'+str(slow),'保持此刻' if slow else '继续配合','我进入徐念薇的体内。','C',['DS_04','DS_16'])
        it=read()['intimate'];assert it['total_orgasms'][h]==int(not slow) and not it['host_phys']['release_count']
        assert (read()['panels'][h]['高潮']==0)==(not slow)
    print('P10 no double care or false automatic peak PASS',flush=True)


def run_all():
    import subprocess
    from concurrent.futures import ThreadPoolExecutor
    main = Path(__file__).resolve()
    suites = [(main, *args) for args in ((), ('--openings',), ('--actions',), ('--relations',), ('--energy',), ('--pace',))]
    suites.extend((script,) for script in sorted(main.parent.glob('N[0-9][0-9]*验收.py')))
    def execute(args):
        options = dict(stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            return subprocess.run([sys.executable, '-B', *args], **options)
        except FileNotFoundError:
            # Some embedded Android runtimes require their launcher on PATH.
            return subprocess.run(['python3', '-B', *args], **options)
    failures = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        for args, result in zip(suites, pool.map(execute, suites)):
            print(args[0].name, *args[1:], 'exit', result.returncode, flush=True)
            sys.stdout.buffer.write(result.stdout)
            sys.stdout.buffer.flush()
            failures += int(result.returncode != 0)
    return int(bool(failures))


if __name__ == '__main__':
    if sys.argv[1:] == ['--all']:
        sys.exit(run_all())
    with isolated() as directory:
        if '--pace' in sys.argv:
            check_energy(directory,pace=True)
        elif '--energy' in sys.argv:
            check_energy(directory)
        elif '--relations' in sys.argv:
            check_relations(directory)
            check_transactions(directory, relations=True)
        elif '--actions' in sys.argv:
            check_actions(directory)
            check_transactions(directory)
        else:
            run(directory)
