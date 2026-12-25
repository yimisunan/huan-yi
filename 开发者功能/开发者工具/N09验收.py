"""在独立新档中验证宿主入口及证据门禁。"""
from 新档机制验收 import isolated
from types import SimpleNamespace
from copy import deepcopy


def run(root):
    import save_store as ss
    import story_progression as sp
    import round_runtime as rr
    import interaction_runtime as ir
    engine=rr._engine(root,root)
    store=rr.RoundStore(root)
    svc=SimpleNamespace(root=root,store=store,start=lambda:None,_save_epoch=lambda:'epoch',_read=lambda:{'jobs':{}},_expire=lambda _:None)
    who='徐念薇'
    st=ss.default_state()
    for name in ('徐志北',who):st['presence'][name]['location']='工作室'
    st['intimate'].update(present_actors=[who],room_confirmed=True,privacy='locked_private')
    host=st['panels']['系统宿主']
    def save():ss.save_bundle(root,st,ss.default_memory_store(prologue_active=False),ss.default_recent(),data_dict={})
    def opts():
        save()
        return {x['id']:x['snippet'] for x in ir.view(store)['relation_options'][who]['options']}
    def record(line,kind='dialogue',request='',room=(who,)):
        body=dict(messages=[dict(kind=kind,text=line,speaker=who)],input=request)
        sp._record_opportunities(st,deepcopy(st),body,room,1,2,[],[])
    def req(n,**kw):return dict(request_id='host-test-'+str(n),save_epoch='epoch',base_revision=rr._revision(store._files()),**kw)
    def reject(fn):
        try:fn()
        except rr.RoundError:return
        raise AssertionError('意外通过')
    record('外标签40×60，回执60×40。正式报价单有返程费。甲案由张三负责，乙案由李四负责。话题被打断')
    for n in (59,60,79,80,99,100):
        host['商业嗅觉']=n
        o=opts()
        assert 'check_art' in o and 'verify' in o and 'verified' not in o,o
        for k,t in [('conflict',60),('terms',80),('compare',100)]:assert (k in o)==(n>=t),(n,k,o)
    base=deepcopy(st)
    for reason in ('表头轴向不同','沿用旧模板'):
        st=deepcopy(base);record('确认'+reason,'thought');record('确认'+reason,room=[])
        assert 'verified' not in opts()
        record('已核实'+reason)
        assert reason in opts()['verified']
    st=base;host=st['panels']['系统宿主']
    slot=st['mechanics']['passive_events'][who]
    slot['misunderstanding']=dict(topic='画稿',loss=1,round=1,message_index=0)
    for n in (67,68,74,75,84,85,94,95,99,100,101):
        host['魅力']=min(100,n);o=opts();tier=engine.charm_tier_info(n)
        assert tier['tier']==sum(n>=t for t in (68,75,85,95)) and tier['can_save']==(n>=100)
        exp_org_bonus = 0.09 if n>=95 else (0.06 if n>=85 else (0.03 if n>=75 else 0.0))
        assert abs(tier['orgasm_mult_bonus']-exp_org_bonus)<1e-9 and tier['release_vigor_cost']==12 and 'ask' in o
        for k,t in [('retry',75),('clarify',85),('invite',95)]:assert (k in o)==(n>=t),(n,o)
    record('好',request=o['retry']);assert 'retry' not in opts()
    st['panels'][who]['被动']=2
    fact=dict(kind='clarified',heroine=who,occurred=True,message_index=1,event_id=who+'/1/0',topic='画稿')
    sp._settle_passives(st,[fact,fact],3,[]);assert st['panels'][who]['好感']==31
    st['intimate']['present_actors']=[];assert not opts();st['intimate']['present_actors']=[who]
    print('PASS 画稿双真相、商业六档、魅力边界与误会去重、未入室')
    skills=[x['id'] for x in sp.HOST_SKILLS];keys={'preflight','coordinate','cover','short_rest'}
    for sk,k in zip(skills,('preflight','coordinate','cover','short_rest')):
        st['mechanics']['host_skills']=[sk];assert set(opts())&keys=={k}
    st['mechanics']['host_skills']=skills;assert set(opts())>=keys and 'spare' not in opts()
    record('确认省下一趟返工');assert 'spare' in opts()
    tag=engine._event_tag('VIGILANCE_01');rumor=engine._event_tag('VIGILANCE_03')
    ev={who:[tag,rumor]};sp._protect_annotation(engine,st,dict(messages=[dict(kind='narration',text='志北收好了私密批注')]),[who],'locked_private',ev,{who:'门外猜测有私密批注'},1,4,[])
    assert ev[who]==[tag]
    engine._apply_vigilance_tags(st['vigilance'],ev,host_skills=skills,leverage_active=True)
    assert st['vigilance']['目标'][who]['发现']>=3
    st['mechanics']['host_skills']=[];host['魅力']=74;save()
    reject(lambda:sp.unlock_host_skill(svc,req(0,skill_id=skills[0])))
    host['经验值']=215;save()
    for n,sk in enumerate(skills,1):
        body=req(n,skill_id=sk);sp.unlock_host_skill(svc,body);assert sp.unlock_host_skill(svc,body)['replayed']
    st=ss.load_bundle(root)[0];host=st['panels']['系统宿主'];assert host['经验值']==0 and host['魅力']==74
    print('PASS 四专长单开和全开、留时、批注、目击、215经验与重试')
    iid='INTEL-001';assert '深圳' not in str(ir.view(store)['intel']['catalog'])
    reject(lambda:sp.acquire_intel(svc,req(5,intel_id=iid)))
    record('徐念薇出示原件，志北核对原始流水，深圳分部流水存在异常','narration');save()
    sp.acquire_intel(svc,req(6,intel_id=iid));st=ss.load_bundle(root)[0]
    for n,(sk,biz,ok) in enumerate([(False,59,False),(False,60,True),(True,44,False),(True,45,True)],7):
        st['mechanics']['host_skills']=skills[:1] if sk else [];st['panels']['系统宿主']['商业嗅觉']=biz;save()
        arm=lambda:sp.toggle_business_leverage(svc,req(n,action='arm',intel_id=iid))
        if ok:arm();sp.toggle_business_leverage(svc,req(n+10,action='disarm',intel_id=iid))
        else:reject(arm)
    assert [sp.host_unlocked_shop_grade(n) for n in (11,12,29,30,54,55)]==['T1','T2','T2','T3','T3','T4']
    assert [sp.effective_shop_price(100,'concierge',host_biz=n)[0] for n in (29,30,60,80,100)]==[100,92,85,75,65]
    print('PASS 情报核验与入库、杠杆60/45、买手价与商城等级')


def transactions(root):
    import save_store as ss
    import story_progression as sp
    import interaction_runtime as ir
    import round_runtime as rr
    name='沈知韫'
    store=rr.RoundStore(root)
    service=SimpleNamespace(root=root,store=store)
    st=ss.default_state();st['panels'][name].update(被动=0,好感=70,堕落=30,羞耻=55)
    st['panels']['系统宿主'].update(魅力=85,商业嗅觉=60)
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
    submit('inspect','请她核对画稿',say('外标签40×60，回执60×40。'))
    assert '表头轴向不同' not in draft('conflict')
    submit('check',draft('conflict'),say('已经核实表头轴向不同。'))
    assert '表头轴向不同' in draft('verified')
    a=submit('issue','听听她的看法',say('我误会了你，以为你改了画稿。'))
    b=submit('clarify',draft('clarify'),say('我确认画稿的误会已经澄清。'))
    assert b['panels'][name]['好感']==a['panels'][name]['好感']+1
    print('PASS 真实提交、画稿证据与魅力85零被动澄清、重放和重载')


if __name__=='__main__':
    with isolated() as root:
        run(root)
        transactions(root)
