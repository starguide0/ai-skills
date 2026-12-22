"""Local LangGraph scheduler; SDD records remain the consent/check authority."""
from contextlib import contextmanager
import importlib.metadata
from typing import TypedDict

from spec_runtime import require

PHASES=('planning','registering','establishing','test_authoring','verify_red','implementing','verifying','reviewing','repairing','completing')
WAITING={'awaiting_decision','awaiting_registration','awaiting_approval','awaiting_manual','awaiting_completion','awaiting_agent'}
TERMINAL={'blocked','completed','setup_complete'}
MAX_TRANSITIONS=30


class ExecutionState(TypedDict):
    ident:str
    phase:str


def runtime_identity():
    try:
        return {name:importlib.metadata.version(name) for name in
                ('langgraph','langgraph-checkpoint','langgraph-checkpoint-sqlite','langchain-core','langsmith')}
    except importlib.metadata.PackageNotFoundError:
        return {'scheduler': 'stdlib'}


def build(engine,checkpointer):
    from langgraph.graph import StateGraph,START,END
    from langgraph.types import interrupt
    builder=StateGraph(ExecutionState)
    count=[0]

    def route(state):
        phase=state['phase']
        if phase in PHASES:return phase
        if phase in WAITING:return 'await_input'
        require(phase in TERMINAL,'Unknown workflow phase: '+str(phase))
        return END

    def node(phase):
        def execute(state):
            ident=state['ident']
            count[0]+=1
            if count[0]>MAX_TRANSITIONS:
                engine.block(ident,engine.load(ident)['phase'],ValueError('Workflow transition budget exhausted'))
                return {'ident':ident,'phase':'blocked'}
            return {'ident':ident,'phase':engine.step(ident,phase)}
        return execute

    def await_input(state):
        # No model dispatch or state mutation before interrupt: LangGraph replays this node.
        job=engine.load(state['ident'])
        if state['phase'] in WAITING:
            interrupt({'id':state['ident'],'phase':job['phase'],'interaction':job.get('interaction')})
        # Resume values cannot approve anything. The guarded API must update SDD records.
        job,_=engine.checked(state['ident'])
        return {'ident':state['ident'],'phase':job['phase']}

    for phase in PHASES:builder.add_node(phase,node(phase))
    builder.add_node('await_input',await_input)
    targets={name:name for name in (*PHASES,'await_input')};targets[END]=END
    builder.add_conditional_edges(START,route,targets)
    for name in (*PHASES,'await_input'):builder.add_conditional_edges(name,route,targets)
    return builder.compile(checkpointer=checkpointer)


@contextmanager
def opened(engine,ident):
    from langgraph.checkpoint.sqlite import SqliteSaver
    from langsmith import tracing_context
    path=engine.directory(ident)/'graph.sqlite3'
    path.parent.mkdir(parents=True,exist_ok=True)
    # Even an inherited LANGSMITH_TRACING setting must not turn this local runner into telemetry.
    with tracing_context(enabled=False),SqliteSaver.from_conn_string(str(path)) as saver:
        yield build(engine,saver),{'configurable':{'thread_id':ident},'recursion_limit':64,'callbacks':[]}


def inspection(engine,ident):
    if not (engine.directory(ident)/'graph.sqlite3').exists():return {'interrupted':False,'next':[]}
    with opened(engine,ident) as (graph,config):
        state=graph.get_state(config)
        return {'interrupted':any(task.interrupts for task in state.tasks),'next':list(state.next)}


ESTABLISHMENT_BOUNDARIES = ('planning', 'test_authoring', 'verify_red', 'implementing', 'verifying')


def run_local(engine, ident, establishment_only):
    # run.json is the durable phase cursor. Only guarded APIs can leave a waiting state.
    for _ in range(MAX_TRANSITIONS):
        job, _ = engine.checked(ident)
        phase = job['phase']
        if phase in TERMINAL or phase in WAITING or (establishment_only and phase in ESTABLISHMENT_BOUNDARIES):
            return
        require(phase in PHASES, 'Unknown workflow phase: ' + str(phase))
        if engine.step(ident, phase) in TERMINAL | WAITING:
            return
    engine.block(ident, engine.load(ident)['phase'], ValueError('Workflow transition budget exhausted'))


def run(engine,ident,force_resume=False,establishment_only=False):
    """Caller owns the request OS guard. No daemon, global service, or model provider is added."""
    if runtime_identity().get('scheduler') == 'stdlib':
        return run_local(engine, ident, establishment_only)
    from langgraph.types import Command
    from langgraph.errors import GraphRecursionError
    job,_=engine.checked(ident)
    if job['phase'] in TERMINAL:return
    with opened(engine,ident) as (graph,config):
        saved=graph.get_state(config)
        require(not saved.values or saved.values.get('ident')==ident,'Graph checkpoint belongs to another request')
        interrupts=[item for task in saved.tasks for item in task.interrupts]
        if interrupts:
            current={'id':ident,'phase':job['phase'],'interaction':job.get('interaction')}
            if not force_resume and current==interrupts[0].value:return
            argument=Command(resume={'observe_validated_sdd_record':True})
        elif saved.next:
            argument=None if saved.next[0]==job['phase'] else {'ident':ident,'phase':job['phase']}
        else:
            argument={'ident':ident,'phase':job['phase']}
        try:
            options={'interrupt_before':list(ESTABLISHMENT_BOUNDARIES)} if establishment_only else {}
            graph.invoke(argument,config=config,durability='sync',**options)
        except GraphRecursionError as exc:
            engine.block(ident,engine.load(ident)['phase'],exc)
