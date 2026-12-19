"""独立进程，仅在新档验收提供的临时目录运行。"""
from 新档机制验收 import isolated
from types import SimpleNamespace
from contextlib import redirect_stdout
from io import StringIO
from copy import deepcopy


def run(root):
    import save_store as ss
    import story_progression as sp
    import story_compiler as sc
    import interaction_runtime as ir
    import round_runtime as rr
    engine = rr._engine(root,root)
    store = rr.RoundStore(root)
    svc = SimpleNamespace(root=root,store=store,start=lambda:None,_save_epoch=lambda:'epoch',_read=lambda:{'jobs':{}},_expire=lambda _:None)
    def save(st):
        ss.save_bundle(root,st,ss.default_memory_store(prologue_active=False),ss.default_recent(),data_dict={})
    def reject(fn):
        try:fn()
        except rr.RoundError:return
        raise AssertionError('unexpected acceptance')
    def seed(lv):
        st=ss.default_state()
        for name in ('徐志北',h):st['presence'][name]['location']='工作室'
        st['panels'][h].update(被动=lv,羞耻=90,好感=60,欲望=50)
        st['intimate'].update(present_actors=[h],room_confirmed=True,privacy='locked_private')
        st['intimate']['control'][h]=16
        return st
    def options(st):
        save(st)
        return {x['id']:x['snippet'] for x in ir.view(store)['relation_options'][h]['options']}
    def msg(t,k='dialogue'):
        return dict(kind=k,text=t,speaker=h if k!='narration' else '')
    def facts(st,text,*messages):
        g={k:{} for k in ('affection_events','ds_events','shame_events')}
        rows=engine.action_facts(messages,[h],player_input=text)
        sp._relation_facts(messages,[h],[h],rows)
        sp._passive_facts(engine,st,dict(input=text,messages=messages),[h],rows,g,st['intimate']['privacy'],'',dict(day=1,time='12:05'))
        return rows
    def beat(st,rows):
        return engine.advance_intimate_state(st,{},facts=rows,active_cast=[h],category='A')
    def stat(lv,group,*ids):
        save(seed(lv))
        with redirect_stdout(StringIO()):
            engine.apply_story_events({group:{h:[engine._event_tag(k) for k in ids]}},None,2,active_cast=[h],action_category='C',physiology_map={},action_index=2,defer_task=True)
        return ss.load_bundle(root)[0]['panels'][h]
    for n,h in enumerate(ss.HEROINES):
        st=seed(0);st['panels']['系统宿主']['经验值']=0;save(st)
        def buy(i):return dict(request_id=f'passive-{n}-{i}',target=h,base_revision=rr._revision(store._files()),save_epoch='epoch')
        reject(lambda:sp.upgrade_passive_skill(svc,buy(0)))
        st['panels']['系统宿主']['经验值']=310;save(st)
        for lv,cost in enumerate((20,50,90,150),1):
            req=buy(lv);rc=sp.upgrade_passive_skill(svc,req)['receipt']
            assert rc['cost_exp']==cost and sp.upgrade_passive_skill(svc,req)['replayed']
            fresh=ss.load_bundle(root)[0];assert fresh['panels'][h]['被动']==lv and fresh['panels'][h]['羞耻']==90
            assert all(fresh['panels'][other]['被动']==0 for other in ss.HEROINES if other!=h)
        assert fresh['panels']['系统宿主']['经验值']==0
        reject(lambda:sp.upgrade_passive_skill(svc,buy(5)))
        print(h,'购买 20/50/90/150、余额、刷新、重放、对象 PASS',flush=True)
        secret=msg('我要把画稿藏在门后','thought')
        reject(lambda:sp._protect_thoughts([secret],['你说我要把画稿藏在门后']))
        sp._protect_thoughts([secret,msg(secret['text'])],[secret['text']])
        assert not sc.sanitize_history_for_context([dict(messages=[secret])])[0]['messages']
        assert stat(0,'shame_events','SHAME_19')['羞耻']-stat(1,'shame_events','SHAME_19')['羞耻']==1
        assert stat(1,'shame_events','SHAME_03')['好感']==stat(2,'shame_events','SHAME_03')['好感']
        for tag in ('DS_08','DS_09','DS_10'):
            assert stat(2,'ds_events',tag)['体力']==stat(3,'ds_events',tag)['体力']
        st=seed(2);issue=msg('我误会了你，以为你改了画稿。')
        sp._settle_passives(st,facts(st,'看画稿',issue),2,[])
        st=ss.normalize_state(st);assert st['panels'][h]['好感']==59
        draft=options(st)['clarify'];reply=msg('我确认画稿的误会已经澄清。')
        for bad in (msg(reply['text'],'thought'),msg('我确认报价的误会已经澄清。'),msg('我不愿继续。'),msg('你在画稿上失约了。')):
            assert not any(r['kind']=='clarified' for r in facts(st,draft,bad))
        rows=facts(st,draft,reply);sp._settle_passives(st,rows,3,[]);sp._settle_passives(st,rows,4,[])
        assert st['panels'][h]['好感']==60 and 'clarify' not in options(st)
        wet=[]
        for lv in (2,3):
            st=seed(lv);beat(st,facts(st,'听她说',msg(h+'主动把节奏交给了徐志北。','narration')))
            assert st['intimate']['control'][h]==17+lv,st['intimate']['control']
            st=seed(lv);engine.advance_intimate_state(st,{},active_cast=[h],category='C',prose_text='我轻吻'+h+'的脚踝。')
            wet.append(st['intimate']['wetness'][h]);assert st['intimate']['control'][h]==16
        assert wet[1]>wet[0]>0,wet
        print(h,'心声、破冰、误会、体耗、天平、湿润',wet,'PASS',flush=True)
        for lv in range(5):
            st=seed(lv);opts=options(st)
            assert ('lv4' in opts)==(lv==4)
            assert sp._is_transfer_gift_rejected(dict(code='transfer_item',recipient=h),{},{},[msg(h+'拒收礼盒。','narration')],target_passive=lv)
            assert not engine.evaluate_wardrobe_wear_gate(st,h,dict(wardrobe=dict(boldness=4)))['direct_allowed']
        for key,lead,pron in [('lv4','host','你'),('lv4_follow','partner','我')]:
            st=seed(4);rows=facts(st,opts[key],msg('好，由'+pron+'带节奏，举手就停。'))
            sp._settle_passives(st,rows,2,[]);beat(st,rows)
            assert st['mechanics']['passive_events'][h]['arrangement']['lead']==lead
            engine.advance_intimate_state(st,{},active_cast=[h],category='C',scene_state=dict(intimate_active=True),prose_text='我轻吻'+h+'的脚踝。')
            st['intimate']['host_phys']['climax']=65;assert 'lv4_sync' in options(st)
            engine.advance_intimate_state(st,{},active_cast=[h],prose_text='手机响了。')
            st=ss.normalize_state(st);draft=options(st)['lv4_resume']
            for k,v in [('privacy','open_public'),('present_actors',[]),('tipsy_turns',{h:1})]:
                alt=deepcopy(st);alt['intimate'][k]=v;assert 'lv4_resume' not in options(alt)
            alt=deepcopy(st);alt['panels'][h]['体力']=0;assert 'lv4_resume' not in options(alt)
            assert not beat(deepcopy(st),facts(st,draft,msg('停一下。')))['resumed_arrangements']
            rows=facts(st,draft,msg('好，按来电前的配合继续。'))
            meta=beat(st,rows);assert meta['resumed_arrangements']=={h:lead} and st['intimate']['scene_active'],rows
            assert 'lv4_resume' not in options(st) and not beat(st,rows)['resumed_arrangements']
        # The same action after a call may retain the prior number and offer roles only once.
        st=seed(4);it=st['intimate'];it.update(scene_active=True,session_beats=1,session_participants=[h])
        st['mechanics']['passive_events'][h]['arrangement']=dict(round=1,message_index=0,lead='partner',practiced=True)
        st['panels'][h]['高潮']=25
        call = engine.advance_intimate_state(st,{},active_cast=[h],prose_text='手机响了。',beat_levels={h:3},prior_panels={h:{'高潮':40}})
        assert call['retained']==[h] and st['panels'][h]['高潮']==40
        draft=options(st)['lv4_resume']
        assert beat(st,facts(st,draft,msg('好，按来电前的配合继续。')))['resumed_arrangements']=={h:'partner'}
        st['panels'][h]['高潮']=25
        again=engine.advance_intimate_state(st,{},active_cast=[h],prose_text='手机响了。',beat_levels={h:3},prior_panels={h:{'高潮':40}})
        assert not again['retained'] and 'lv4_resume' not in options(st)
        for approved in (False,True):
            st=seed(4);it=st['intimate'];it.update(scene_active=True,session_beats=1,session_participants=[h])
            it['host_phys'].update(climax=55,desire=10)
            rows=facts(st,options(st)['lv4_sync'],msg('好，我们一起试试。' if approved else '我再想想。'),
                       msg(h+'主动握住我的下身直到我射出。'+h+'攀上高潮。','narration'))
            meta=engine.advance_intimate_state(st,dict(ds_events={h:[engine._event_tag('DS_17')]}),active_cast=[h],facts=rows,category='C',scene_state=dict(intimate_active=True))
            assert meta['synced_climax']==approved,(approved,rows,meta)
        print(h,'私密安排、两种带领、接回、同步入口、失效 PASS',flush=True)


def transactions(root):
    import save_store as ss
    import story_progression as sp
    import interaction_runtime as ir
    import round_runtime as rr
    name='沈知韫'
    store=rr.RoundStore(root)
    service=SimpleNamespace(root=root,store=store)
    st=ss.default_state();st['panels'][name].update(被动=4,好感=70,堕落=30,羞耻=55)
    st['intimate'].update(present_actors=[name],privacy='locked_private',room_confirmed=True)
    st['intimate']['control'][name]=16
    ss.save_bundle(root,st,ss.default_memory_store(prologue_active=False),ss.default_recent(),data_dict={})
    tasks = {'jobs': {}, 'latest': ''}
    decision = dict(prompt='接下来怎么做', options=[dict(id=k, text=v) for k,v in zip('ABC', ['坐下','倒茶','询问画稿的位置'])])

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

    def say(text):return dict(kind='dialogue',speaker=name,text=text)
    def submit(key,text,msg,cat='A'):
        req,_=prepare('txn-'+key,text,[msg],scene=dict(present_actors=[name],privacy='locked_private',**({'intimate_active':True} if key=='practice' else {})) if key!='begin' else None,cat=cat)
        store.submit(req);assert store.submit(req)['replayed']
        return ss.load_bundle(root)[0]
    def draft(key):return next(o['snippet'] for o in ir.view(store)['relation_options'][name]['options'] if o['id']==key)
    submit('begin','继续当前剧情',narr('沈知韫坐在窗前。'))
    a=submit('issue','听听她的看法',say('我误会了你，以为你改了画稿。'))
    b=submit('clarify',draft('clarify'),say('我确认画稿的误会已经澄清。'))
    assert b['panels'][name]['好感']==a['panels'][name]['好感']+1
    submit('plan',draft('lv4'),say('好，由你带节奏，举手就停。'))
    c=submit('practice','亲吻沈知韫的脚踝',narr('我轻吻沈知韫的脚踝。'),'C')
    assert c['mechanics']['passive_events'][name]['arrangement']['practiced']
    assert c['intimate']['scene_active']
    call=submit('call','听听动静',narr('手机响了。'))
    assert call['intimate']['withdrawal_tracker'][name]['turns'],call['intimate']['withdrawal_tracker']
    d=submit('resume',draft('lv4_resume'),say('好，按来电前的配合继续。'))
    assert d['intimate']['scene_active'] and not d['mechanics']['passive_events'][name]
    print('同日七拍事务、刷新和重放 PASS')


if __name__=='__main__':
    with isolated() as root:
        import sys
        if '--transaction' not in sys.argv:run(root)
        transactions(root)
