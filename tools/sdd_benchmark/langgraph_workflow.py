"""Scenario-only fixture preparation around the ordinary SDD verification phase."""
import workflow


class BenchmarkWorkflow(workflow.Workflow):
    def __init__(self, root, worker=None, review=None, repair=None, codex='codex', prepare_verification=None):
        super().__init__(root, worker=worker, review=review, repair=repair, codex=codex)
        self.prepare_verification = prepare_verification

    def verify(self, job):
        if self.prepare_verification:
            before = self.snapshot()
            job['in_flight'] = {'role': 'verification_preparation', 'snapshot': before}
            self.save(job)
            self.prepare_verification(self.arguments(job))
            self.checked(job['id'])
            workflow.sdd.require(self.snapshot() == before, 'Verification preparation changed protected project inputs')
            job.pop('in_flight', None)
            self.save(job)
        return super().verify(job)
