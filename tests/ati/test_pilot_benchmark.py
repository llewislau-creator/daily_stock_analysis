import unittest
from unittest.mock import patch,MagicMock
from src.services import ati_pilot_benchmark as p

class PilotTests(unittest.TestCase):
    def fault(self,values,times,message):
        child=MagicMock()
        child.poll.return_value=None
        with patch.object(p.CG.__class__,"read_text",return_value="999997440"), patch.object(p,"memory",side_effect=values), patch.object(p.os,"sched_getaffinity",return_value={0}), patch.object(p.subprocess,"Popen",return_value=child), patch.object(p.time,"monotonic",side_effect=times), patch.object(p.time,"sleep"):
            with self.assertRaisesRegex(RuntimeError,message):
                p.run("reference",5)
        child.kill.assert_called_once()
        child.wait.assert_called_once()

    def test_memory_threshold_kills_child(self):
        self.fault([345000000,400000000,800000000],[0],"memory stop")

    def test_timeout_kills_child(self):
        self.fault([345000000,400000000,400000000],[0,121],"timeout")

    def test_monitor_failure_kills_child(self):
        self.fault([345000000,RuntimeError("monitor failed")],[0],"monitor failed")

    def test_preflight_refuses_child(self):
        with patch.object(p.CG.__class__,"read_text",return_value="999997440"), patch.object(p,"memory",return_value=500000000), patch.object(p.subprocess,"Popen") as child:
            with self.assertRaisesRegex(RuntimeError,"headroom"):
                p.run("reference",5)
            child.assert_not_called()

    def test_stage_mismatch(self):
        a=dict(manifest_id="a",sessions=5,events=20,evaluations=3680)
        b=dict(a,manifest_id="b")
        with patch.object(p,"run",side_effect=[a,b]), patch.object(p,"compare") as compare:
            with self.assertRaisesRegex(ValueError,"Pilot mismatch"):
                p.run_stage(5)
            compare.assert_not_called()

    def test_sequence_stops_on_failure(self):
        with patch.object(p,"run_stage",side_effect=[{},RuntimeError("failed")]) as stage:
            with self.assertRaisesRegex(RuntimeError,"failed"):
                p.run_sequence(60)
            self.assertEqual([x.args[0] for x in stage.call_args_list],[5,20])

    def test_sequence_order(self):
        with patch.object(p,"run_stage",return_value={}) as stage:
            self.assertEqual(len(p.run_sequence(60)),3)
            self.assertEqual([x.args[0] for x in stage.call_args_list],[5,20,60])

    def test_invalid_configuration(self):
        for mode,n in (("bad",5),("reference",True),("optimized",6)):
            with self.assertRaises(ValueError): p.run(mode,n)
