from app.agent.messages import Task, TaskList


class PlannerAgent:
    """요청 분석/도구 선택 LLM은 메인 그래프가 호출하고, 검증된 계획을 작업으로 변환한다."""
    @staticmethod
    def tasks(tools: list[dict], revision: int) -> TaskList:
        tasks=[]
        candidate=None
        for index, item in enumerate(tools):
            fixed={key:value for key,value in item["arguments"].items() if key in {
                "token_address","hours","starts_at","ends_at","plan_id",
            }}
            task=Task(id=f"r{revision}-t{index}",tool=item["name"],arguments=item["arguments"],fixed_arguments=fixed,
                      depends_on=[candidate] if candidate and "token_address" in fixed else [])
            tasks.append(task)
            if task.tool=="find_token_pools": candidate=task.id
        return TaskList(revision=revision,tasks=tasks)
