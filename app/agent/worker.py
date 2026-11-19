"""정상 실행은 규칙으로 처리하고, 수정 가능한 실패에서만 모델을 호출한다."""
from pydantic import ValidationError

from app.agent.llm import LLMFailure
from app.agent.messages import Task, WorkResult, WorkerDecision
from app.schemas import failure


RECOVERABLE={"NO_RESULT","NO_POOLS","NO_SECURITY_DATA","NOT_FOUND","INVALID_ARGUMENT"}


class WorkerAgent:
    def __init__(self, registry, llm, max_retries=2, llm_enabled=True):
        self.registry,self.llm=registry,llm
        self.max_retries,self.llm_enabled=max_retries,llm_enabled

    def perform(self, task: Task, invoke, emit) -> WorkResult:
        args=dict(task.arguments)
        calls=0
        attempts=0
        while True:
            try:
                schema=self.registry.tools[task.tool][0]
                validated=schema.model_validate(args).model_dump(mode="json")
                if any(validated.get(key)!=value for key,value in task.fixed_arguments.items()):
                    raise ValueError("fixed argument changed")
            except (KeyError,ValidationError,ValueError):
                return WorkResult(task_id=task.id,tool=task.tool,response=failure("INVALID_ARGUMENT","필수 인자 또는 고정 인자를 확인하세요.").model_dump(),
                                  arguments=args,attempts=attempts,llm_calls=calls,reason="필수 인자 누락·고정 인자 변경은 모델에 넘기지 않습니다.")
            response=invoke(task,validated,attempts)
            attempts+=1
            result=WorkResult(task_id=task.id,tool=task.tool,response=response,arguments=validated,attempts=attempts,llm_calls=calls)
            if response["ok"]:
                return result
            code=response["error"]["code"]
            result.reason=response["error"]["message"]
            if code not in RECOVERABLE or not self.llm_enabled or attempts>self.max_retries:
                return result
            if not (set(schema.model_fields)-set(task.fixed_arguments)):
                result.request_replan=True
                result.reason="수정할 수 있는 인자가 없어 LLM 없이 Planner에 계획 변경을 요청합니다."
                emit("worker_decision",{"task_id":task.id,"tool":task.tool,"action":"replan","reason":result.reason,"llm_used":False})
                return result
            try:
                calls+=1
                decision=WorkerDecision.model_validate(self.llm.recover(task.model_dump(mode="json"),validated,response["error"],schema.model_json_schema()))
                emit("worker_decision",{"task_id":task.id,"tool":task.tool,**decision.model_dump(mode="json"),"llm_used":True})
                result.llm_calls=calls
                result.reason=decision.reason
                if decision.action!="retry":
                    result.request_replan=decision.action=="replan"
                    return result
                new_args=schema.model_validate(decision.arguments).model_dump(mode="json")
                if any(new_args.get(key)!=value for key,value in task.fixed_arguments.items()) or new_args==validated:
                    result.reason="고정 인자 변경 또는 동일 입력 재시도를 차단했습니다."
                    result.request_replan=True
                    return result
                args=new_args
            except (LLMFailure,ValidationError):
                result.llm_calls=calls
                result.reason="Worker의 복구 판단을 검증하지 못해 원래 실패를 유지합니다."
                return result
