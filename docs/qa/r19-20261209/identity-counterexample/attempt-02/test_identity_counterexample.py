"""Controlled offline counterexample using the candidate's real Runner and existing fixture classes."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import dataclasses

HERE = Path(__file__).resolve().parent
MANIFEST = json.loads((HERE / 'frozen-source-manifest.json').read_text(encoding='utf-8'))
SOURCE = Path(MANIFEST['source_root'])
assert sys.flags.dont_write_bytecode, 'Must run under -B'
assert os.environ.get('PYTEST_DISABLE_PLUGIN_AUTOLOAD') == '1'

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def check_frozen():
    current = {r['path']:digest(SOURCE/r['path']) for r in MANIFEST['sources']}
    assert current == {r['path']:r['sha256'] for r in MANIFEST['sources']}, 'Candidate source drifted since freeze'
    return current

check_frozen()
sys.path.insert(0,str(SOURCE))
spec = importlib.util.spec_from_file_location('existing_app_context_fixture',SOURCE/'tests/unit/test_app_context_runner.py')
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
from seetouch.core.action import Action, ActionOutput
from seetouch.core.runner import Runner
from seetouch.core.task import Task
from seetouch.safety.guard import Guard
import seetouch.harness.video_results as video_results

# No candidate code, fixture source, device bridge or live reasoner is replaced.
# Reject accidental subprocess/network use from this point through the real Runner execution.
def prohibit_external(event,args):
    if event in ('socket.connect','socket.getaddrinfo','subprocess.Popen','os.system'):
        raise RuntimeError('External access prohibited in this offline counterexample: '+event)
sys.addaudithook(prohibit_external)

BILI='tv.danmaku.bili'
NOTE='com.omgodse.notally'
FIRST='首项视频的列表标题'
OTHER='另一视频的完整标题'
TITLE_BOUNDS=(20,350,400,390)
REC_BOUNDS=(20,500,500,700)

def inside(bounds,x,y):return bounds[0]<=x<bounds[2] and bounds[1]<=y<bounds[3]

class Device(fixture.CrossAppDevice):
    def __init__(self):
        super().__init__(BILI)
        self.phase='list'
        self.written=''
        self.actions=[]
    def ui_elements(self):
        if self.app==BILI:
            if self.phase=='list':
                return [{'resource':'search_edit','text':'关键词','bounds':(30,20,400,60)},
                        {'resource':'title','class':'TextView','package':BILI,'text':FIRST,
                         'result_role':'video','result_title':FIRST,'result_list_start':True,
                         'bounds':TITLE_BOUNDS}]
            if self.phase=='headerless_first_detail':
                return [{'resource':'recommendation','class':'TextView','package':BILI,
                         'text':'打开推荐的另一视频','clickable':True,'bounds':REC_BOUNDS}]
            assert self.phase=='other_detail'
            # Same native metadata shape as the existing fixture's canonical detail.
            return [{'resource':'title','class':'TextView','package':BILI,'text':OTHER,
                     'result_role':'detail','result_title':OTHER,'result_list_start':False,
                     'bounds':(20,120,500,200)}]
        assert self.app==NOTE
        return [{'resource':'EnterTitle','class':'EditText','focused':True,'editable':True,
                 'text':self.written,'bounds':(20,60,900,120)}]
    def click(self,x,y):
        normalized=[x,y]
        width,height=self.screen_size()
        x,y=int(x*width/1000),int(y*height/1000)
        before=self.phase
        if self.phase=='list':
            assert inside(TITLE_BOUNDS,x,y),('not the first title',x,y)
            self.phase='headerless_first_detail'
        elif self.phase=='headerless_first_detail':
            assert inside(REC_BOUNDS,x,y),('not the recommendation',x,y)
            self.phase='other_detail'
        else:
            raise AssertionError(('unexpected extra click',self.phase,x,y))
        self.actions.append({'action':'CLICK','from':before,'to':self.phase,'point_normalized':normalized,'point_pixels':[x,y]})
    def resolve_app(self,name):
        assert name=='Notally'
        return NOTE
    def open_resolved_app(self,package):
        assert self.phase=='other_detail' and package==NOTE
        self.actions.append({'action':'OPEN','from_app':self.app,'to_app':package,'retained_phase':self.phase})
        self.app=package
    def type_text(self,text):
        assert self.app==NOTE
        self.actions.append({'action':'TYPE','text':text,'retained_phase':self.phase})
        self.written=text
    def focused_text(self):return self.written

def test_recommendation_detail_is_accepted_as_ranked_first_title():
    before=check_frozen()
    assert Path(sys.modules[Runner.__module__].__file__).resolve()==(SOURCE/'seetouch/core/runner.py').resolve()
    assert Path(video_results.__file__).resolve()==(SOURCE/'seetouch/harness/video_results.py').resolve()
    imported={name:{'path':str(Path(mod.__file__).resolve()),'sha256':digest(mod.__file__)}
              for name,mod in list(sys.modules.items()) if name.startswith('seetouch.') and
              getattr(mod,'__file__',None) and Path(mod.__file__).suffix=='.py' and
              Path(mod.__file__).resolve().is_relative_to(SOURCE.resolve())}
    device=Device()
    reasoner=fixture.ScriptedReasoner([
        ActionOutput(action=Action('CLICK',{'point':[500,200]})),
        ActionOutput(action=Action('CLICK',{'point':[260,300]})),
        fixture.open_app('Notally'),
        ActionOutput(action=Action('TYPE',{'text':OTHER})),
        fixture.complete(),
    ])
    runner=Runner(device,reasoner,guard=Guard(request_fn=lambda _: {'approved':True}),
                  runs_dir=HERE/'runs',action_settle_seconds=0)
    goal='搜索‘关键词’，把搜索结果里第一条独立视频的完整标题保存到笔记'
    result=runner.run(Task(goal,task_id='offline-r19-identity-counterexample'))
    trace=fixture.trace(HERE/'runs','offline-r19-identity-counterexample')
    events=[e for row in trace for e in row['interactions']]
    opens=[e for e in events if e['type']=='ranked_video_open']
    details=[e for e in events if e['type']=='ranked_video_detail']
    mismatches=[e for e in events if e['type']=='source_title_mismatch']
    after=check_frozen()
    for meta in imported.values():assert digest(meta['path'])==meta['sha256'],'Imported candidate changed during test'
    report={'counterexample_reproduced':device.written==OTHER and bool(details),
            'product_contract_satisfied':False,'completed':result.completed,
            'source_hashes_before':before,'source_hashes_after':after,
            'candidate_source_unchanged':before==after,
            'runner_module':str(Path(sys.modules[Runner.__module__].__file__).resolve()),
            'video_results_module':str(Path(video_results.__file__).resolve()),
            'imported_candidate_modules':imported,
            'runtime_flags':{'dont_write_bytecode':sys.flags.dont_write_bytecode,'pytest_cache_plugin_disabled':True,
                             'plugin_autoload_disabled':True,'external_network_subprocess_blocked':True},
            'synthetic_case':True,'native_metadata_is_fixture_input':True,
            'native_encoder_or_emulator_tested':False,'real_model_used':False,
            'first_list_title':FIRST,'other_detail_title':OTHER,'actually_written':device.written,
            'device_fixture_actions':device.actions,
            'runner_action_types':[x['action_type'] for x in trace],
            'ranked_video_open':opens,'ranked_video_detail':details,'source_title_mismatch':mismatches,
            'prompts':reasoner.instructions,
            'run_result':dataclasses.asdict(result)}
    (HERE/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:report[k] for k in ['counterexample_reproduced','completed','candidate_source_unchanged',
          'runner_action_types','first_list_title','other_detail_title','actually_written',
          'ranked_video_open','ranked_video_detail','source_title_mismatch']},ensure_ascii=False))
    assert len(opens)==1 and opens[0]['list_title']==FIRST
    assert device.actions[0]['to']=='headerless_first_detail' and device.actions[1]['to']=='other_detail'
    assert len(details)==1 and details[0]['list_title']==FIRST and details[0]['title']==OTHER
    assert report['runner_action_types']==['CLICK','CLICK','OPEN','TYPE','COMPLETE']
    assert device.written==OTHER and not mismatches and result.completed
