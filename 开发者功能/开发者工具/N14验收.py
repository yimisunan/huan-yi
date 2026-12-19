"""Offline receipt consistency and cross-feature undo checks."""
from 新档机制验收 import isolated, check_energy
from copy import deepcopy
import json
import sys


def verify(root, store, seed, submit, local, read):
    import save_store as ss
    import story_progression as sp
    import interaction_runtime as ir
    import 存档清理器 as cleaner
    seed(clock=None)
    submit('joint-begin','BEGIN','SYSTEM','继续当前剧情')
    st=seed()
    name='沈知韫'
    st['mechanics']['visits'][name]['aware']=dict(day=1,round=1,message_index=1)
    st['mechanics']['specializations'].update(owned=['compare'],equipped='compare')
    st['mechanics']['achievements']=[dict(id='draft_counts',actor=name,goal='return_fee',round=1)]
    st['intimate']['body_dev'][name]['foot']=99
    _,ms,recent=ss.load_bundle(root)
    ss.save_bundle(root,st,ms,recent)
    before=deepcopy(read())
    for key, tier, expected in [('joint-fixed-b','B',(4,0,4)), ('joint-custom','A',(7,6,1))]:
        prev=read()
        # Direct RoundStore submissions exercise the same before/after snapshot hooks as the service.
        cleaner.stage_undo_snapshot(root,key,current_round=prev['runtime']['action_index']+1)
        receipt=submit(key,'B','B','倒茶') if tier=='B' else submit(key)
        cleaner.promote_undo_snapshot(root,key)
        amounts=tuple(receipt[k] for k in ('reserved','refunded','net_cost'))
        assert amounts==expected and amounts[0]-amounts[1]==amounts[2],amounts
        row=receipt['cost_detail']
        assert row['tier']==tier and row['original']==sp.COSTS[tier]
        assert row['quoted']-row['protected']==amounts[2]
        assert prev['panels']['系统宿主']['体力']-read()['panels']['系统宿主']['体力']==amounts[2]
        assert ir.view(store)['growth']['records'][0]['name']=='草稿也算数'
        print(key,amounts,row,'PASS')
    if '--receipt' in sys.argv:
        print(json.dumps(receipt,ensure_ascii=False))
    for i in (1,2):
        cleaner.restore_latest_undo(root,request_id='restore-joint-'+str(i))
        current=read()
        target=prev if i==1 else before
        for k in ('visits','achievements','specializations','first_triggers','host_opportunities'):
            assert current['mechanics'][k]==target['mechanics'][k],k
        assert current['panels']==target['panels'] and current['intimate']['body_dev']==target['intimate']['body_dev']
    print('two undos, costs, visits, progression and achievement continuity PASS')


if __name__=='__main__':
    with isolated() as work:
        check_energy(work,callback=verify)
