"""按用户动作恢复 PostgreSQL 内的业务进度，每次图执行只处理一个阶段，人工确认仍由原事务完成。"""
from typing import Any, TypedDict

from fastapi import HTTPException
from langgraph.graph import StateGraph, START, END
from psycopg.types.json import Jsonb

from app.agents.v2_stages import AGENTS
from app.core.database import execute,query_one
from app.core.workspace import ai_allowed, workspace
from app.services.skill_registry import ACTIONS, compile_skills


class Work(TypedDict, total=False):
    stage:str
    action:str
    topic:str
    project:str
    ai:bool
    inputs:dict
    skills:list
    matches:list
    result:Any


def route(state):
    if state["ai"]:
        if not ai_allowed.get():
            raise HTTPException(403,"未开通 AI 权限")
        if state["action"] not in ACTIONS[state["stage"]]:
            raise HTTPException(422,"阶段与动作不匹配")
        skills, log=compile_skills(state["stage"],state["action"],state["project"],state["topic"])
        return {"skills":skills,"matches":log}
    return {"skills":[],"matches":[]}


def build():
    graph=StateGraph(Work)
    graph.add_node("select_skills",route)
    graph.add_edge(START,"select_skills")
    graph.add_conditional_edges("select_skills",lambda s:s["stage"],{k:k for k in AGENTS})
    for name,agent in AGENTS.items():
        graph.add_node(name,agent)
        graph.add_edge(name,END)
    return graph.compile()


pipeline=build()


def events(pid,lid,stage,action,inputs,topic="",ai=True):
    row=query_one("""SELECT l.stage,p.kind,p.name,l.name AS lot FROM v2_lot l
                     JOIN v2_project p ON l.project_id=p.id WHERE l.id=%s AND p.id=%s""",(lid,pid))
    if not row:
        raise HTTPException(404,"标段不存在")
    if row["stage"]<int(stage[1]) and action!="search":
        raise HTTPException(409,"请先完成上游确认")
    state=Work(stage=stage,action=action,inputs=inputs,ai=ai,project=row["kind"],
               topic=" ".join([row["name"],row["lot"],topic]))
    status="interrupted"
    trace=[]
    try:
        for kind,update in pipeline.stream(state,stream_mode=["updates","custom"]):
            if kind=="custom":
                yield update
            elif "select_skills" in update:
                trace=update["select_skills"]["matches"]
            elif stage in update:
                status="success"
                if stage!="S4":
                    yield update[stage]["result"]
    except Exception:
        status="failed"
        raise
    finally:
        if ai and trace:
            execute("""INSERT INTO bidcraft_auth.skill_runs(scope,lot,stage,action,matches,status)
                       VALUES (%s,%s,%s,%s,%s,%s)""",(workspace.get(),lid,stage,action,Jsonb(trace),status))


def run(*args,**kwargs):
    result,=events(*args,**kwargs)
    return result


class Progress(TypedDict, total=False):
    read: bool
    planned: bool
    verified: bool
    written: bool
    approved: bool
    stage: int


def build_progress():
    """从已持久化的确认状态逐关恢复；任一上游失效时回到第一处未完成的阶段。"""
    graph=StateGraph(Progress)
    gates=("read","planned","verified","written","approved")
    def visit(number):
        def arrive(state):
            return {"stage":number}
        return arrive
    def passed(field):
        def decide(state):
            return "advance" if state.get(field) else "wait"
        return decide
    for i in range(1,7):
        graph.add_node(f"S{i}",visit(i))
    graph.add_edge(START,"S1")
    for i,field in enumerate(gates,1):
        graph.add_conditional_edges(f"S{i}",passed(field),{"advance":f"S{i+1}","wait":END})
    graph.add_edge("S6",END)
    return graph.compile()


progress_graph=build_progress()


def progress(*,read,planned=False,verified=False,written=False,approved=False):
    return progress_graph.invoke(Progress(read=read,planned=planned,verified=verified,
                                          written=written,approved=approved))["stage"]
