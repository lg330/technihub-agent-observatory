from observatory.core.sanitizer import Pseudonymizer
from observatory.listener.core import IncomingRequest, ListenerNode


class BrokenSink:
    def write(self, event):
        raise RuntimeError("OOM command not allowed when used memory > 'maxmemory'")


def test_request_still_answered_when_recording_fails():
    node = ListenerNode(sink=BrokenSink(), pseudonymizer=Pseudonymizer(master_salt="test-master-salt-0123456789", research_salt="test-research-salt-0123456789"))
    reply = node.handle(IncomingRequest(method="GET", url="/llms.txt", client_ip="192.0.2.1", headers={}))
    assert reply.status == 200
