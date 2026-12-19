from 新档机制验收 import isolated
from pathlib import Path
from types import SimpleNamespace
from contextlib import redirect_stdout
from io import StringIO
from copy import deepcopy
import sys


def run(root, out):
    import save_store as ss, round_runtime as rr, story_progression as sp
    e=rr._engine(root,root)
    store=rr.RoundStore(root)
    svc=SimpleNamespace(root=root,store=store,start=lambda:None,_save_epoch=lambda:'epoch',_read=lambda:{'jobs':{}},_expire=lambda _:None)
    mem=ss.default_memory_store(prologue_active=False)
    def save():ss.save_bundle(root,st,mem,ss.default_recent(),data_dict={})
    def tx(fn,**kw):
        save()
        req=dict(request_id=f'n10-{store._ledger()["sequence"]+1}',save_epoch='epoch',base_revision=rr._revision(store._files()),**kw)
        receipt=fn(svc,req)['receipt']
        assert fn(svc,req)['replayed']
        st.update(ss.load_bundle(root)[0])
        return receipt
    def host():return st['panels']['系统宿主']
    def econ(tags,cat='B',ok=True):
        path=root/'panel.txt';path.write_text(ss.render_memory_txt(st,mem))
        host().update(e.process_host_system(tags,{},str(path),action_floor=e.ACTION_ECONOMY_FLOOR[cat] if ok else None,host_skills=st['mechanics']['host_skills']))
    def balance():return host()['积分'],host()['经验值']
    h='徐念薇'; st=ss.default_state();save()
    for i in range(10):e.apply_story_events({},None,i+2,action_category='B',effective_progress=True,defer_task=True,action_index=i+1)
    st=ss.load_bundle(root)[0];assert balance()==(30,20),balance()
    tx(sp.upgrade_passive_skill,target=h);assert balance()==(30,0)
    for code,(_,owner,required) in sp.ACHIEVEMENTS.items():
        who=owner or h; facts=dict.fromkeys(required,True); facts.update(delivery_id='a',protection_id='b')
        prev=deepcopy(st)
        assert not sp.record_achievement(st,code,who,'g',1,**dict(facts,**{required[-1]:False}))
        assert sp.record_achievement(st,code,who,'g',1,**facts)
        save(); st=ss.load_bundle(root)[0]
        assert not sp.record_achievement(st,code,who,'g',20,**facts)
        assert sp.record_achievement(prev,code,who,'g',1,**facts)
    tx(sp.specialize,mode='try',spec_id='compare')
    assert sp.growth_view(st)['locked'] and not sp.growth_view(st)['free']
    from unittest.mock import patch
    from 存档开局随机盲盒 import OPENING_TASKS
    st['runtime']['action_index']=22
    parsed=dict(cost=dict(kind='action'),sleep=dict(kind='none'))
    body=dict(input=sp.SPECIALIZATIONS['compare'][2],messages=[])
    sp.settle_growth(st,deepcopy(st),{},[],body,parsed,False)
    assert not any(c['snippet'] for c in sp.growth_view(st)['choices'])
    sp.settle_growth(st,deepcopy(st),{},[],body,parsed,True)
    assert not sp.growth_view(st)['locked'] and not sp.growth_view(st)['free']
    st=ss.default_state()
    tags=[e._event_tag(f'HOST_{k:02}') for k in (1,1,5,7,7,9)]
    econ(tags);assert balance()==(20,17),balance()
    for k in (1,5,9):
        values=[]
        for level in (79,80):
            st=ss.default_state();host()['商业嗅觉']=level
            econ([e._event_tag(f'HOST_{k:02}')]);values.append(balance())
        assert (values[1]>values[0])==(k==9),(k,values)
    st=ss.default_state()
    ks=dict(keepsake_adds=[dict(owner=h,name=n,kind='accessory') for n in ('丝带','手帕')])
    def collect():return e.advance_intimate_state(st,{},active_cast=[h],scene_state=ks)['economy_bonus']
    assert collect()==dict(pts=6,exp=4)
    st['intimate']['keepsakes']=[];st['runtime']['action_index']=21;save();st=ss.load_bundle(root)[0]
    assert collect()==dict(pts=0,exp=0)
    st=ss.default_state();st['tasks']['current']=dict(OPENING_TASKS['zhiyun_morning_zipper'],id='TASK-001',issue_round=1,complete_round=None,status='进行中');save()
    e.apply_story_events(dict(host_events=[e._event_tag('HOST_06')]),None,2,action_category='B',effective_progress=True)
    st=ss.load_bundle(root)[0];assert len(st['tasks']['pending_items'])==1
    before=balance();save()
    req=dict(request_id='claim-failure',base_revision=rr._revision(store._files()),save_epoch='epoch')
    with patch.object(sp,'_publish_deterministic_stage',side_effect=OSError('injected')):
        try:sp.claim_task_reward(svc,req)
        except OSError:pass
        else:raise AssertionError('missing failure')
    assert not sp.claim_task_reward(svc,req)['replayed'] and sp.claim_task_reward(svc,req)['replayed']
    st=ss.load_bundle(root)[0];assert balance()==before and len(st['items']['active'])==1 and not st['tasks']['pending_items']
    print('保底、三轨、珍藏、领奖失败重试、成就、试用 PASS' ,file=sys.stderr,flush=True)
    out.write('# N10 成长核算\n\n从零余额按已接受标签调用宿主、生命周期和部位结算，购买走真实事务。每十拍一天，每拍十分钟，每第十拍无进展。日初按整夜回满体力和耐力并重载，按档扣体力。时间和事件为输入，首环取开局库中的积分或商业目标，未走模型、剧情预约和完整预扣。关系场次按有部位进度的人物和日期去重。HOST 列为注册表编号，空列表表示无轨道，仍可有保底。满级后试用仅验证入口状态。每笔为积分/经验。\n')
    for line in range(3):
        st=ss.default_state(); assert balance()==(0,0)
        sid=('nianwei_midnight_clue','wanqing_blackout_ladder','zhiyun_boardroom_summon')[line]
        if OPENING_TASKS[sid]['attr']=='好感':sid='zhiyun_morning_zipper'
        st['tasks']['current']=dict(OPENING_TASKS[sid],id='TASK-001',issue_round=1,complete_round=None,status='进行中')
        bought=armed=intel=False; scenes=set(); paid=0; full=None; spent=0
        out.write('\n## '+['亲密','日常','商业混合'][line]+'\n\n|拍/日/时|对象、HOST 与首破|收入|消费及节点|余额|\n|---|---|---|---|---|\n')
        for i in range(1,81):
            who=ss.HEROINES[(i-1)%3] if line==1 else h
            day=(i-1)//10+1; slot=(i-1)%10; ok=slot!=9
            if slot==0:
                host()['体力']=100; st['intimate']['scene_active']=False
                st['intimate']['host_phys']['vigor']=100
                st['runtime']['clock']=dict(day=day,time='09:00')
                save();st=ss.load_bundle(root)[0]
            cat='C' if (slot==0 and line!=1 or line==1 and i%4==1) else 'B' if i%3 else 'A'; cost=sp.COSTS[cat];assert host()['体力']>=cost
            host()['体力']-=cost; paid+=int(ok);st['runtime']['action_index']=i
            ids=[] if not ok else ([9] if line==2 and i%2 else [5 if i%4==0 else 8] if line==1 else [2 if i%5==0 else 1] if i%4 else [])
            cond=dict(intensity=cat,effective_progress=ok,npc=who,scene='工作室',action_changed=ok,stress_signals=0,breakout_triggered=[])
            b=dict(current_round=i,memory_deltas=dict(round_conditions=cond),micro_state_changes={},counter_updates={},system_log='',host_events=[e._event_tag(f'HOST_{k:02}') for k in ids],ds_events={})
            r,st['lifecycle'],st['micro_states'],st['counters']=rr._derive_lifecycle(e,b,st,active_cast=[who])
            if e._event_tag('HOST_07') in r['host_events']:ids.append(7)
            if not ok:assert 7 not in ids and not st['counters']['连续守护回合']
            p,x=balance(); econ(r['host_events'],cat,ok)
            meta=e.advance_intimate_state(st,{},active_cast=[who],category=cat,scene_state=dict(intimate_active=True) if cat=='C' else {},prose_text=f'我轻吻{who}的手腕。' if ok and (line!=1 or i%4==1) else '我坐下。')
            if any(row['effective'] for row in meta['body_credits']):scenes.add((day,who))
            notes=[]
            if st['tasks']['current']['status']=='进行中':
                save()
                reward=e.process_task_system(None,i+1,e.MEMORY_FILE)
                if reward:
                    st=ss.load_bundle(root)[0]
                    for attr,amount in reward.items():host()[attr]+=amount
                    tx(sp.claim_task_reward)
                    notes.append(f"首环 {sid} +{reward['积分']}/{reward['经验值']} 已领")
            a,z=balance()
            if not ok:assert (p,x)==(a,z)
            if meta['body_cues_unlocked']:notes.append('招牌解锁')
            if meta['cue_triggered']:notes.append('招牌生效')
            if not bought and a>=10:
                tx(sp.redeem_shop_item,item_id='SHOP-001');bought=True;notes.append('薄荷糖')
            if line==2 and not intel and host()['商业嗅觉']>=10:
                st['intimate'].update(present_actors=[who], room_confirmed=True)
                for guest in (who,'徐志北'):st['presence'][guest]['location']='工作室'
                proof=dict(kind='narration',speaker='',text='徐念薇出示原件，志北核对原始流水，深圳分部流水存在异常。')
                sp._record_opportunities(st,deepcopy(st),dict(input='核对原件',messages=[proof]),[who],day,i,[],[])
                assert 'INTEL-001' in st['mechanics']['host_opportunities']['intel']
                notes.append('核验原件')
                tx(sp.acquire_intel,intel_id='INTEL-001');intel=True;notes.append('情报')
            if line==2 and 'biz_mastery' not in st['mechanics']['host_skills'] and z>=60:
                tx(sp.unlock_host_skill,skill_id='biz_mastery');notes.append('商战统御')
            if line==2 and intel and not armed and host()['商业嗅觉']>=60:
                tx(sp.toggle_business_leverage,action='arm',intel_id='INTEL-001');armed=True;notes.append('准备杠杆')
            lv=st['panels'][who]['被动']
            if lv<4 and host()['经验值']>=(20,50,90,150)[lv]:
                tx(sp.upgrade_passive_skill,target=who);notes.append(f'被动{lv+1}')
                if lv==3:full=i
            elif lv==4:
                for key,(_,price,_) in sp.SPECIALIZATIONS.items():
                    if key not in st['mechanics']['specializations']['owned'] and z>=price:
                        tx(sp.specialize,mode='buy',spec_id=key);notes.append(key);break
            if full and i==full+1:
                tx(sp.specialize,mode='try',spec_id='compare');notes.append('试用对照两版')
                sp.settle_growth(st,deepcopy(st),meta,[],body,parsed,False)
            if full and i==full+2:
                assert not any(c['snippet'] for c in sp.growth_view(st)['choices'])
                notes.append('保留基本维持选项，试用已消耗')
            u,v=balance();spent+=z-v
            out.write(f'|{i}/{day}/{9+slot//6:02}:{slot%6*10:02}|{who} {cat} {ids} {meta["economy_notes"]}|{a-p}/{z-x}|{a-u}/{z-v} {"、".join(notes)}|{u}/{v}|\n')
        assert scenes and len(st["tasks"]["history"])==1 and not st["tasks"]["pending_items"]
        summary=f'有效付费 {paid}，有进度场次 {len(scenes)}，经验支出 {spent}，首次四级 {full or "未到达"}，余额 {balance()}。'
        print(line,summary,file=sys.stderr,flush=True);out.write('\n'+summary+'\n')


if __name__=='__main__':
    with isolated() as work,redirect_stdout(StringIO()):
        out=StringIO();run(work,out)
    if '--report' in sys.argv:(Path(__file__).resolve().parents[2]/'AI撰写/N10成长核算.md').write_text(out.getvalue())
    print('N10 PASS')
