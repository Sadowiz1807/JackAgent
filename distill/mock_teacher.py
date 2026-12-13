"""Deterministic teacher fixture, no network, workspace scanning or model invocation."""
import copy


class MockTeacher:
    def __init__(self, responses):
        self.responses = copy.deepcopy(responses)
        self.requests = []

    def respond(self, request):
        self.requests.append(copy.deepcopy(request))
        key = (request['role'], request['request_id'])
        if key not in self.responses:
            raise ValueError('no explicit fixture for role/request; no real fallback')
        return {'format':'teacher-response/1.0','request_id':request['request_id'],
                'request_hash':request['request_hash'],'role':request['role'],
                'status':'completed','output':copy.deepcopy(self.responses[key]),
                'teacher':{'agent':'deepseek-harness','session_id':'mock-fixture', 'context_isolated':True}}
