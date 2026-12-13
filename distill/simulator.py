"""One deterministic read-state fixture pack. Never accesses local machine state."""
import copy
from contracts.schema import validate_schema
from contracts.serialize import snapshot_id


class ReadStateSimulator:
    def __init__(self, value=7, *, request_id='req_001', read_request_id='req_002', task_id='task_1'):
        if type(value) is not int:
            raise ValueError('integer fixture required')
        self.value = value
        self.request_id = request_id
        self.read_request_id = read_request_id
        self.task_id = task_id
        self.events = []

    def initial(self):
        schema={'type':'object','properties':{},'required':[],'additionalProperties':False}
        snap={'schema_version':'root-step/2.0','request_id':self.request_id,'task_id':self.task_id,
              'task_revision':1,'snapshot_id':'snap_000000000000',
              'trigger':{'type':'user_request','event_id':'evt_000001','turn_id':'turn_0001','payload':{}},
              'task':{'task_id':self.task_id,'label':'Tác vụ thử — đọc giá trị','goal':'Đọc giá trị trạng thái thử nghiệm.',
                      'status':'READY','revision':1,'acceptance_criteria':[{'criterion_id':'c1','text':'Giá trị đã được đọc và có nguồn.',
                      'required':True,'kind':'action_state','verification':'readback'}],
                      'facts':[],'open_questions':[],'steps':[],'pending_calls':[]},
              'latest_message':{'id':'msg_0001','turn_id':'turn_0001','text_raw':'Đọc giá trị trạng thái thử nghiệm.',
                                'text_normalized':'đọc giá trị trạng thái thử nghiệm','explicit_target':None,'reply_to':None,'asr':None},
              'observations':[],'skills':[],'capabilities':[{'name':'test.read_state','version':'1.0.0','description':'Đọc giá trị fixture.',
                  'input_schema':schema,'output_schema':{'type':'object','properties':{'value':{'type':'integer'}},'required':['value'],'additionalProperties':False},
                  'execution':{'effect':'read','requires_confirmation':False,'idempotency':'natural','timeout_ms':1000,'verification':'readback'}}],
              'retrieved_memory':[],'recent_steps':[],
              'budget':{'model_steps_remaining':12,'tool_calls_remaining':20,'context_tokens_remaining':2048},
              'policy':{'external_search_enabled':False,'cross_task_context':'explicit_reference_only','auto_complete_enabled':False,
                        'confirmation_required_effects':['destructive','external'],'max_parallel_calls':1,'skill_enforcement':'strict',
                        'research_lang':'vi_then_en','research_allow_domains':[],'research_block_domains':[]}}
        snap['snapshot_id']=snapshot_id(snap)
        validate_schema(snap,'root-step-2.0')
        self.events=[{'event_id':'evt_000001','type':'fixture_started'}]
        return snap

    def read(self, snapshot):
        result=copy.deepcopy(snapshot)
        result.update(request_id=self.read_request_id,task_revision=3,latest_message=None)
        result['task']['revision']=3
        result['trigger']={'type':'tool_result','event_id':'evt_000003','turn_id':None,'payload':{}}
        result['observations']=[{'id':'obs_state','source':'test.read_state','source_event_ids':['evt_000002'],
            'observed_at':'2026-01-01T00:00:00.000Z','revision':3,'trust':'tool_output',
            'resource':{'key':'fixture.state','revision':1},'data':{'value':self.value},
            'verification':{'status':'verified','method':'readback','source_event_ids':['evt_000002']}}]
        result['budget']['model_steps_remaining']-=1
        result['budget']['tool_calls_remaining']-=1
        result['snapshot_id']=snapshot_id(result)
        validate_schema(result,'root-step-2.0')
        self.events.extend([{'event_id':'evt_000002','type':'fixture_read','data':{'value':self.value}},
                            {'event_id':'evt_000003','type':'fixture_observation'}])
        return result
